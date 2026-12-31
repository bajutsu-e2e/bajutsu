// serve.author.mjs — cross-panel layout wiring (platform sync, codegen, tiling), the Author tab,
// and the boot sequence. The ENTRY module (BE-0247): the page loads this one with
// <script type="module">, and it imports the other serve.*.mjs sections, so the whole graph is
// pulled in and every section body has evaluated before this module's body runs. That is why this
// file's top-level code (the wiring below, and the boot at the end) may use the imports directly,
// and why it — not each section — owns the explicit init order: it calls initPanels/initCrawl/
// initMetrics before booting. It registers syncPlatform / replayCodegen / authorInit /
// authorRefresh in core's sectionHooks, which serve.core.mjs (and panels) dispatch through at
// runtime — the registry is what keeps the module graph acyclic (BE-0560 unit 4).
import {
  $, esc, getJSON, renderGradeBadge, wireDoctor,
  showView, loadConfig, loadVersion, loadSims, refreshAiAvailability, state, loadLabels,
  unavailableReason, openScreen, syncViewAddress, registerHooks,
} from './serve.core.mjs';
import {latest, runVerdict} from './serve.pure.mjs';
import {NARROW_MQ, prefersReducedMotion, motionOff, initAppearance} from './serve.theme.mjs';
import './serve.design.mjs';  // registers loadDesign in sectionHooks
import './serve.settings.mjs';  // registers the Settings/Admin entry reads in sectionHooks
import {initPanels} from './serve.panels.mjs';
import {initCrawl} from './serve.crawl.mjs';
import {initMetrics} from './serve.metrics.mjs';
import {initOrgsView} from './serve.orgs.mjs';
import {initWorkersView} from './serve.workers.mjs';
import {initAccountView} from './serve.account.mjs';
import {initRunSet} from './serve.runset.mjs';
import {initEvidence, holdShareAddress, followShareLink, setDrilldown, showKind} from './serve.evidence.mjs';
import {initCollections, followCollectionLink} from './serve.collections.mjs';
import {parseCollectionQuery, parseGroupQuery, parseScreenQuery, parseShareQuery, parseViewQuery, takeReturnQuery} from './serve.share.mjs';

// authorInit / authorRefresh / applyCaptureCapability are assigned by the Author-tab IIFE below and
// reached by core's showView / loadShared / loadConfig through sectionHooks; declared here as
// lets so the registration below can wrap them in delegating functions that read the current
// assignment at call time, rather than the `window.*` globals BE-0202 used.
let authorInit=()=>{}, authorRefresh=()=>{}, applyCaptureCapability=()=>{}, authorOpenAt=async()=>{};
let authorConfirmDiscard=()=>true, authorDiscard=()=>{};

// Wire the section modules' listeners first — their bodies only define; this entry module owns the
// explicit order. This must run before applyLayoutTier() below ever mounts the tiler: mount()
// rebuilds each view and detaches the Record view's optional Run-result pane (which holds
// #rec-runclose etc.), so initPanels has to bind those controls while they are still in the DOM —
// the order the old concatenated load had (panels loaded before author's tiling) and which BE-0247
// must preserve. initTiling() itself only builds the SPECS array now and is harmless to precede;
// the invariant binds on mount(), which a later NARROW_MQ change can trigger long after this runs.
initPanels();
initCrawl();
initMetrics();
initOrgsView();
initWorkersView();
initAccountView();
initRunSet();
initEvidence();
initCollections();

// Device UI is platform-specific: iOS controls (simulators, device pickers, erase, alert-dismiss)
// show only for an iOS backend, web controls (the headed/show-browser toggle) only for web. The
// backend is fixed per app by config (no UI override), so each panel follows the selected app's
// backend (data-backend) and shows only that platform's controls. Applies to Record/Replay/Crawl.
function isIosBackend(v){v=(v||'').trim().toLowerCase();return v===''||v==='ios'||v==='xcuitest';}
function isAndroidBackend(v){v=(v||'').trim().toLowerCase();return v==='adb'||v==='android'||v==='uiautomator';}
function appBackend(appSel){const a=$(appSel),o=a&&a.selectedOptions&&a.selectedOptions[0];return (o&&o.dataset.backend)||'';}
function syncPlatform(panelSel,appSel){
  const ios=isIosBackend(appBackend(appSel));
  // Inline display wins over the layout rules on .hhead/.sims/.checks/.row (the `hidden`
  // attribute's UA display:none would lose to them); removeProperty restores the CSS value.
  document.querySelectorAll(panelSel+' .iosonly').forEach(el=>{
    if(ios)el.style.removeProperty('display');else el.style.setProperty('display','none','important');
  });
  // A binary only a native target ships (BE-0555): hidden for a web target, where none applies.
  const native=ios||isAndroidBackend(appBackend(appSel));
  document.querySelectorAll(panelSel+' .nativeonly').forEach(el=>{
    if(native)el.style.removeProperty('display');else el.style.setProperty('display','none','important');
  });
  document.querySelectorAll(panelSel+' .webonly').forEach(el=>{
    if(ios)el.style.setProperty('display','none','important');else el.style.removeProperty('display');
  });
}
function wirePlatform(panelSel,appSel){
  const re=()=>syncPlatform(panelSel,appSel);
  if($(appSel))$(appSel).addEventListener('change',re);  // selecting an app re-evaluates the platform
  re();
}
wirePlatform('#panel-run','#target');
wirePlatform('#panel-record','#rec-target');
wirePlatform('#panel-crawl','#crawl-target');
wirePlatform('#panel-author','#au-target');

// Readiness panels (BE-0148): the Replay and Record forms each check the selected target.
wireDoctor({btn:'#dr-check',status:'#dr-status',badge:'#dr-grade',checks:'#dr-checks',findings:'#dr-findings'},
  ()=>$('#target').value);
wireDoctor({btn:'#recdr-check',status:'#recdr-status',badge:'#recdr-grade',checks:'#recdr-checks',findings:'#recdr-findings'},
  ()=>$('#rec-target').value);

// Shared codegen wiring for a view (BE-0137): an emit selector synced to the target's backend, a
// Generate button that POSTs the selected scenario to /api/codegen, and a result panel with copy /
// download. The Author and Replay views both call this — one endpoint, one client behaviour. `ids`
// names the view's elements, `getScenario` returns the scenario path (or "" when none is selected).
// Returns {sync, reset} so the caller can re-pick the emit and drop a stale result on its own events.
// One delegated dispatch for this module's own screens (BE-0560 unit 3, rule 4): makeCodegen
// and the Author IIFE register (selector, type, handler) triples here instead of binding per
// element; initAuthorDelegation() attaches one listener per event type to each screen root
// (Author and Replay — makeCodegen serves both) and dispatches on the closest matching
// selector. The type list is fixed, not derived from the registrations in place at init: the
// dispatch reads the live `delegated` list, so a registration added later still fires, and
// every registration whose selector matches runs — two overlapping selectors both fire, the
// way two addEventListener calls would. What stays per-element, as rule-4 exceptions: the
// splitter and tiling drag/resize handlers, listeners on window/document, and wirePlatform's
// change listeners (cross-panel shell sync on the panels' static selects, not this module's
// rendered markup).
const delegated=[];
function on(sel,type,fn){delegated.push({sel,type,fn})}
const DELEGATED_TYPES=['click','change','input','keydown','mousedown','mousemove','mouseout','focusout','scroll'];
function initAuthorDelegation(){
  for(const rootSel of ['#view-authoring','#view-replay']){
    const root=$(rootSel);if(!root)continue;
    for(const type of DELEGATED_TYPES){
      // scroll does not bubble, so its listener captures from the root down to the textarea.
      root.addEventListener(type,e=>{
        for(const d of delegated){
          if(d.type!==type)continue;
          const el=e.target.closest&&e.target.closest(d.sel);
          if(el)d.fn(e,el);
        }
      },type==='scroll');
    }
  }
}

function makeCodegen(ids,targetSel,getScenario){
  let result=null;
  const setStat=(msg,cls)=>{const s=$(ids.status);if(s){s.textContent=msg;s.className='status'+(cls?' '+cls:'');}};
  function reset(){$(ids.panel).hidden=true;result=null;}
  function sync(){const b=appBackend(targetSel);$(ids.emit).innerHTML=isIosBackend(b)
    ?'<option value="xcuitest">XCUITest</option>'
    :isAndroidBackend(b)?'<option value="uiautomator">UI Automator</option>'
    :'<option value="playwright">Playwright</option>';}
  on(ids.btn,'click',async()=>{
    const scenario=getScenario();
    if(!scenario){setStat('Load a scenario first.');return;}
    const emit=$(ids.emit).value;
    $(ids.btn).disabled=true;setStat('Generating '+emit+' code…','run');
    try{
      const r=await fetch('/api/codegen',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target:$(targetSel).value,scenario:scenario,emit:emit})});
      const d=await r.json();
      if(d.error){setStat(d.error,'ng');return;}
      result=d;$(ids.title).textContent=d.filename;$(ids.code).textContent=d.code;$(ids.panel).hidden=false;
      setStat('Generated '+d.filename,'ok');
    }catch(e){setStat(String(e),'ng');}
    finally{$(ids.btn).disabled=false;}
  });
  on(ids.copy,'click',async()=>{
    if(!result)return;
    try{await navigator.clipboard.writeText(result.code);setStat('Copied '+result.filename+' to clipboard','ok');}
    catch(e){setStat('Copy failed: '+e,'ng');}
  });
  on(ids.download,'click',()=>{
    if(!result)return;
    const url=URL.createObjectURL(new Blob([result.code],{type:'text/plain'}));
    const a=document.createElement('a');a.href=url;a.download=result.filename;
    // Revoke on the next tick: revoking synchronously after click() can truncate the download in
    // some browsers (Safari) before the blob navigation starts.
    document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),0);
  });
  on(ids.close,'click',reset);
  return {sync,reset};
}
const CODEGEN_IDS=pfx=>({emit:'#'+pfx+'-emit',btn:'#'+pfx+'-codegen',panel:'#'+pfx+'-codegen-panel',
  title:'#'+pfx+'-codegen-title',code:'#'+pfx+'-codegen-code',copy:'#'+pfx+'-codegen-copy',
  download:'#'+pfx+'-codegen-download',close:'#'+pfx+'-codegen-close'});

// Replay view: generate from the selected scenario (#scn) + target (#target); status shares #status.
const replayCodegen=makeCodegen({...CODEGEN_IDS('rp'),status:'#status'},'#target',()=>$('#scn').value);

// Resizable panels: each view has gutter bars between its grid columns. Dragging one resizes the
// column to its left via a CSS var on the <main>'s grid-template; widths persist in localStorage.
const SPLIT_KEY='bajutsu-splits';
function restoreSplits(){
  let v={};try{v=JSON.parse(localStorage.getItem(SPLIT_KEY)||'{}')}catch{/* storage may be blocked or corrupt: keep the default */}
  document.querySelectorAll('main .gutter').forEach(g=>{const w=v[g.dataset.var];if(w)g.closest('main').style.setProperty(g.dataset.var,w)});
}
let drag=null;
function initSplitters(){
  document.querySelectorAll('main .gutter').forEach(g=>g.addEventListener('mousedown',e=>{
    e.preventDefault();
    const row=g.classList.contains('row'),b=g.previousElementSibling.getBoundingClientRect();
    drag={g,main:g.closest('main'),v:g.dataset.var,row,pos:row?e.clientY:e.clientX,size:row?b.height:b.width,min:+g.dataset.min||120,max:+g.dataset.max||900};
    g.classList.add('dragging');document.body.style.userSelect='none';document.body.style.cursor=row?'row-resize':'col-resize';
  }));
  window.addEventListener('mousemove',e=>{
    if(!drag)return;
    drag.main.style.setProperty(drag.v,Math.max(drag.min,Math.min(drag.max,drag.size+(drag.row?e.clientY:e.clientX)-drag.pos))+'px');
  });
  window.addEventListener('mouseup',()=>{
    if(!drag)return;
    drag.g.classList.remove('dragging');document.body.style.userSelect='';document.body.style.cursor='';
    let v={};try{v=JSON.parse(localStorage.getItem(SPLIT_KEY)||'{}')}catch{/* storage may be blocked or corrupt: keep the default */}
    v[drag.v]=drag.main.style.getPropertyValue(drag.v);
    try{localStorage.setItem(SPLIT_KEY,JSON.stringify(v))}catch{/* storage may be blocked or full: the choice just does not persist */}
    drag=null;
  });
}
function clearSplits(){
  // Cancel an in-flight gutter drag first, as unmount() does for a panel drag / divider resize:
  // otherwise its next mousemove re-applies the px width removed just below, and body keeps
  // user-select:none and the resize cursor.
  if(drag){drag.g.classList.remove('dragging');document.body.style.userSelect='';document.body.style.cursor='';drag=null;}
  document.querySelectorAll('main .gutter').forEach(g=>g.closest('main').style.removeProperty(g.dataset.var));
}

// Tiling layout (Record/Replay): drag a panel's grip and drop on another panel's edge to split
// that way (up/down/left/right), or on its center to swap the two. Dividers resize both axes and
// the layout tree persists in localStorage. A node is either a leaf (panel key) or a split
// {d:'row'|'col', k:[node…], s:[size…]}. The evidence library, Record, Replay, Crawl, and Author tile.
function initTiling(){
  // Bumped when the default layouts change, so a saved layout from before the left-list navigation
  // does not pin the old arrangement.
  const KEY='bajutsu-tiles-v2';
  const SPECS=[
    // The evidence library (BE-0554): the run list, the report it opens, and the action pane.
    {id:'view-evidence',def:{d:'row',k:['list','report','actions'],s:[3,6,2]},sel:{list:'.left',report:'.evcenter',actions:'.evactions'}},
    {id:'view-replay',def:{d:'row',k:['controls',{d:'col',k:['report','log'],s:[3,2]}],s:[2,3]},sel:{controls:'.left',log:'.logpanel',report:'.report'}},
    {id:'view-record',def:{d:'row',k:['controls',{d:'col',k:['log','yaml'],s:[1,1]}],s:[1,2]},sel:{controls:'.left',log:'.rec-stack .logpanel',yaml:'.rec-stack .yamlpanel',report:'.rec-stack .rec-report-panel'},optional:['report']},
    {id:'view-crawl',def:{d:'row',k:['controls',{d:'col',k:['graph',{d:'row',k:['plan','console'],s:[1,1]}],s:[3,2]}],s:[2,3]},sel:{controls:'.left',graph:'.crawl-graph-panel',plan:'.crawl-plan-panel',console:'.crawl-console-panel'}},
    // Author (BE-0263): the editor gets its own dominant pane, controls + steps stack on the left, the
    // screen sits on the right. All four panes are always present (nothing shows/hides like Record's
    // Run-result), so none is optional. controls outweighs steps (3:2, not 1:1): unlike Record/Replay's
    // '.left', Author's controls card is sized to its content (serve.views.css .au-controls-card{flex:0 0
    // auto}, so Run/Load stay reachable without scrolling — see that rule's comment) rather than
    // flexing to fill whatever the split leaves it. An even split clips the Load button below the
    // divider on a typical viewport; 3:2 gives the card room for its own natural height.
    {id:'view-authoring',def:{d:'row',k:[{d:'col',k:['controls','steps'],s:[3,2]},'yaml','screen'],s:[1,3,2]},sel:{controls:'.left',steps:'.rec-stack .au-steps-card',yaml:'.rec-stack .yamlpanel',screen:'.rec-stack .au-screen-card'}},
  ];
  const leaves=n=>typeof n==='string'?[n]:n.k.flatMap(leaves);
  // A tree is valid when its leaves are unique, all known panels, and include every REQUIRED panel.
  // Optional panels (e.g. Record's Run-result) may be absent — so hiding one keeps the tree valid.
  const valid=(t,keys,optional=[])=>{try{const l=leaves(t);const req=keys.filter(k=>!optional.includes(k));return new Set(l).size===l.length&&l.every(k=>keys.includes(k))&&req.every(k=>l.includes(k));}catch(e){return false;}};
  let saved={};
  try{saved=JSON.parse(localStorage.getItem(KEY)||'{}');}catch{/* storage may be blocked or corrupt: keep the default */}
  const views=[];
  let pdrag=null,ind=null,rsz=null;
  const save=()=>{const s={};views.forEach(V=>s[V.spec.id]=V.tree);try{localStorage.setItem(KEY,JSON.stringify(s));}catch{/* storage may be blocked or full: the choice just does not persist */}};
  const keyOf=(V,el)=>Object.keys(V.panel).find(k=>V.panel[k]===el);
  function render(V,node){
    if(typeof node==='string'){const el=V.panel[node];el.classList.add('tile-leaf');el.style.height='auto';el.style.minWidth='0';el.style.minHeight='0';return el;}
    const sp=document.createElement('div');sp.className='tile-split tile-'+node.d;
    node.k.forEach((kid,i)=>{
      if(i>0){
        const dv=document.createElement('div');dv.className='tile-divider';
        // A stable data-testid so a scenario can grab one specific divider (dogfood drag-resize):
        // name it by the two leaves it separates when both are panels, else a per-view running index.
        const a=node.k[i-1],b=node.k[i];
        dv.dataset.testid=V.id+'.divider.'+((typeof a==='string'&&typeof b==='string')?a+'-'+b:'n'+(V.dvc++));
        dv.addEventListener('mousedown',e=>startResize(V,e,dv,node,i));sp.appendChild(dv);
      }
      const el=render(V,kid);el.style.flex=(node.s[i]??1)+' 1 0';sp.appendChild(el);
    });
    return sp;
  }
  // Each leaf's weight share (integer %) within its parent split, mirrored into a visually-hidden
  // readout on the panel so a scenario can assert the layout numerically (the web backend reads no
  // geometry, only the accessibility tree). It reflects node.s — the very weights a resize mutates —
  // so a divider drag that wrongly disturbs a non-adjacent panel shows up as a changed readout.
  function shareInto(node,out){
    if(typeof node==='string')return;
    const sum=node.s.reduce((a,b)=>a+(+b||0),0)||1;
    node.k.forEach((kid,i)=>{if(typeof kid==='string')out[kid]=Math.round(100*(+node.s[i]||0)/sum);else shareInto(kid,out);});
  }
  function reflectSizes(V){
    const out={};shareInto(V.tree,out);
    for(const k in V.panel){
      let r=V.panel[k].querySelector(':scope>.tile-size');
      if(!r){r=document.createElement('span');r.className='tile-size sr-only';r.dataset.testid=V.id+'.size.'+k;V.panel[k].appendChild(r);}
      r.textContent=k in out?String(out[k]):'';
    }
  }
  const rebuild=V=>{
    V.dvc=0;
    // Double-buffered pane reconstruction (BE-0191 unit 4): render() *moves* the live panel nodes into
    // the new root, so to animate the old layout out we keep a deep clone of it — a visual ghost held
    // absolute over the view — while the rebuilt root animates in, then drop the ghost. The ghost's
    // data-testid attributes are stripped so the primary selector ladder can't match it. What actually
    // keeps a run deterministic, though, is the reduced-motion guard: with reduced_motion=reduce forced
    // by the Playwright backend the ghost is never created and this collapses to a plain replaceChildren
    // with no duplicate DOM at all. It is also skipped when the token opts out (--motion-view-leave:none).
    const old=V.view.querySelector(':scope>.tile-root');
    const leave=getComputedStyle(document.documentElement).getPropertyValue('--motion-view-leave').trim();
    const ghost=(old&&!prefersReducedMotion()&&leave&&leave!=='none')?old.cloneNode(true):null;
    const r=render(V,V.tree);r.classList.add('tile-root');
    V.view.replaceChildren(r);
    if(ghost){
      // Strip stale state classes first: if rebuild() fires again before a prior transition's
      // animationend (two rapid drag-drop reorders, or recReportShow/recReportHide toggled fast),
      // the cloned root still carries .is-entering. Adding .is-leaving on top would leave both classes
      // coexisting; CSS source order then resolves the conflicting animation shorthand, not intent.
      // Strip data-testid AND id so the ghost can't be reached by the selector ladder, by
      // document.getElementById, or by aria-* idrefs / <label for> while the leave animation plays.
      // aria-hidden so assistive tech ignores the stale ghost content during the ~150ms it's in the DOM.
      ghost.classList.remove('is-entering');ghost.classList.add('is-leaving');ghost.removeAttribute('data-testid');ghost.removeAttribute('id');ghost.setAttribute('aria-hidden','true');
      ghost.querySelectorAll('[data-testid],[id]').forEach(n=>{n.removeAttribute('data-testid');n.removeAttribute('id');});
      // Match on e.target so a descendant's animationend (e.g. a .running spinner bubbling up) doesn't
      // tear the listener down early — the root's own leave/enter animation is the one that ends it.
      const drop=e=>{if(e.target!==ghost)return;ghost.removeEventListener('animationend',drop);ghost.remove();};
      ghost.addEventListener('animationend',drop);
      V.view.appendChild(ghost);
      // Guard the enter with the same motionOff check closeModal uses for the leave side: if a token
      // sets --motion-view-enter:none (an asymmetric per-token override the contract explicitly allows),
      // animation-name:none means no animationend fires and the class + listener would leak without it.
      if(!motionOff('--motion-view-enter')){
        r.classList.add('is-entering');
        const done=e=>{if(e.target!==r)return;r.removeEventListener('animationend',done);r.classList.remove('is-entering');};
        r.addEventListener('animationend',done);
      }
    }
    reflectSizes(V);
  };
  function startResize(V,e,dv,node,i){
    e.preventDefault();const row=node.d==='row',a=dv.previousElementSibling,b=dv.nextElementSibling;
    const ra=a.getBoundingClientRect(),rb=b.getBoundingClientRect(),tot=row?ra.width+rb.width:ra.height+rb.height,start=row?e.clientX:e.clientY,s0=row?ra.width:ra.height;
    // s holds flex weights, not pixels: redistribute only this pair's combined weight so the other
    // siblings keep their proportions. Mapping pixels→weight by the pair's px↔weight ratio keeps the
    // pair's total weight invariant across moves.
    const w=(node.s[i-1]??1)+(node.s[i]??1);
    dv.classList.add('dragging');document.body.style.userSelect='none';document.body.style.cursor=row?'col-resize':'row-resize';
    const mv=ev=>{const n0=Math.max(80,Math.min(tot-80,s0+(row?ev.clientX:ev.clientY)-start)),wa=w*n0/tot,wb=w-wa;node.s[i-1]=wa;node.s[i]=wb;a.style.flex=wa+' 1 0';b.style.flex=wb+' 1 0';reflectSizes(V);};
    const up=()=>{rsz=null;window.removeEventListener('mousemove',mv);window.removeEventListener('mouseup',up);dv.classList.remove('dragging');document.body.style.userSelect='';document.body.style.cursor='';save();};
    window.addEventListener('mousemove',mv);window.addEventListener('mouseup',up);rsz=up;
  }
  const zdir=z=>(z==='left'||z==='right')?'row':'col';
  function removeLeaf(n,key){
    if(typeof n==='string')return n===key?null:n;
    const k=[],s=[];n.k.forEach((c,i)=>{const r=removeLeaf(c,key);if(r!==null){k.push(r);s.push(n.s[i]??1);}});
    return k.length===0?null:k.length===1?k[0]:{d:n.d,k,s};
  }
  function insertBeside(n,tgt,key,z){
    const dir=zdir(z),before=(z==='left'||z==='top');
    if(typeof n==='string')return n===tgt?{d:dir,k:before?[key,n]:[n,key],s:[1,1]}:n;
    const i=n.k.findIndex(c=>c===tgt);
    if(i>=0){
      if(n.d===dir){const k=n.k.slice(),s=n.s.slice();k.splice(before?i:i+1,0,key);s.splice(before?i:i+1,0,s[i]??1);return {d:n.d,k,s};}
      return {d:n.d,k:n.k.map((c,j)=>j===i?{d:dir,k:before?[key,c]:[c,key],s:[1,1]}:c),s:n.s.slice()};
    }
    return {d:n.d,k:n.k.map(c=>insertBeside(c,tgt,key,z)),s:n.s.slice()};
  }
  const swapKeys=(n,a,b)=>typeof n==='string'?(n===a?b:n===b?a:n):{d:n.d,k:n.k.map(c=>swapKeys(c,a,b)),s:n.s.slice()};
  function normalize(n){
    if(typeof n==='string')return n;
    const k=[],s=[];n.k.forEach((c,i)=>{const x=normalize(c);if(typeof x!=='string'&&x.d===n.d){k.push(...x.k);s.push(...x.s);}else{k.push(x);s.push(n.s[i]??1);}});
    return k.length===1?k[0]:{d:n.d,k,s};
  }
  function showInd(t,z){
    if(!ind){ind=document.createElement('div');ind.className='tile-dropind';document.body.appendChild(ind);}
    const r=t.getBoundingClientRect();let x=r.left,y=r.top,w=r.width,h=r.height;
    if(z==='left')w/=2;else if(z==='right'){x+=w/2;w/=2;}else if(z==='top')h/=2;else if(z==='bottom'){y+=h/2;h/=2;}
    ind.style.cssText=`display:block;left:${x}px;top:${y}px;width:${w}px;height:${h}px`;
  }
  const hideInd=()=>{if(ind)ind.style.display='none';};
  SPECS.forEach(spec=>{
    const view=document.getElementById(spec.id);if(!view)return;
    const panel={};for(const k in spec.sel){const el=view.querySelector(spec.sel[k]);if(el)panel[k]=el;}
    const keys=Object.keys(panel);if(!keys.length)return;
    const optional=spec.optional||[];
    const V={spec,view,panel,keys,optional,id:spec.id.replace('view-',''),dvc:0,tree:(saved[spec.id]&&valid(saved[spec.id],keys,optional))?saved[spec.id]:spec.def};
    keys.forEach(k=>{
      const g=document.createElement('div');g.className='tile-grip';g.title='drag to move / swap';g.textContent='⠿';
      g.addEventListener('mousedown',e=>{e.preventDefault();pdrag={V,key:k};panel[k].classList.add('tile-dragging');document.body.classList.add('reordering-active');document.body.style.userSelect='none';document.body.style.cursor='grabbing';});
      panel[k].insertBefore(g,panel[k].firstChild);  // first in flow: the handle reserves its own strip
    });
    views.push(V);
  });
  // Record's optional Run-result pane is added/removed with the same insert/remove-leaf machinery a
  // drag uses, so the run handlers can show it on Run and its X can dismiss it.
  const recV=views.find(v=>v.spec.id==='view-record');
  const inTree=()=>leaves(recV.tree).includes('report');
  // The pane may have been shown or dismissed while untiled (narrow tier), so reconcile the tree with
  // its visibility before building — otherwise a visible pane missing from the tree is detached.
  function syncReport(){
    if(!recV.panel.report)return;   // the spec loop skips a pane whose selector doesn't match
    const shown=!recV.panel.report.hidden;
    if(shown&&!inTree())recV.tree=insertBeside(recV.tree,'yaml','report','bottom');
    else if(!shown&&inTree())recV.tree=removeLeaf(recV.tree,'report')||recV.tree;
  }
  // mount() tiles every view; unmount() puts back the exact pre-tiling DOM (the narrow-tier CSS keys
  // off main>[data-pane], .rec-stack and .viewswitch, all of which the tiled root drops). The home
  // snapshot is taken per mount, so markup added while untiled survives the next unmount (#1801).
  function mount(){
    // Idempotent: a second mount() with no unmount() between would snapshot the already-tiled DOM as
    // V.homes and lose the pre-tiling children (.viewswitch/.rec-stack/gutters) for good.
    if(views.some(V=>V.view.querySelector(':scope>.tile-root')))return;
    views.forEach(V=>{
      const parents=new Set([V.view,...Object.values(V.panel).map(el=>el.parentNode)]);
      V.homes=[...parents].map(p=>({p,kids:[...p.childNodes]}));
      V.styles=Object.fromEntries(V.keys.map(k=>[k,V.panel[k].style.cssText]));
      if(V===recV)syncReport();
      rebuild(V);
    });
    if(recV){
      state.recReportShow=()=>{recV.panel.report.hidden=false;if(!inTree()){recV.tree=insertBeside(recV.tree,'yaml','report','bottom');rebuild(recV);}};
      state.recReportHide=()=>{if(inTree()){recV.tree=removeLeaf(recV.tree,'report')||recV.tree;rebuild(recV);}recV.panel.report.hidden=true;};
    }
  }
  function unmount(){
    if(pdrag){pdrag.V.panel[pdrag.key].classList.remove('tile-dragging');document.body.classList.remove('reordering-active');document.body.style.userSelect='';document.body.style.cursor='';pdrag=null;}
    if(rsz)rsz();
    hideInd();
    views.forEach(V=>{
      V.homes.forEach(({p,kids})=>p.replaceChildren(...kids));
      V.keys.forEach(k=>{
        const el=V.panel[k];el.classList.remove('tile-leaf');el.style.cssText=V.styles[k];
        const r=el.querySelector(':scope>.tile-size');if(r)r.remove();
      });
    });
    state.recReportShow=null;state.recReportHide=null;
  }
  window.addEventListener('mousemove',e=>{
    if(!pdrag)return;
    const el=document.elementFromPoint(e.clientX,e.clientY),t=el&&el.closest('.tile-leaf');
    if(!t||!pdrag.V.view.contains(t)||t===pdrag.V.panel[pdrag.key]){pdrag.t=null;hideInd();return;}
    const r=t.getBoundingClientRect(),zx=(e.clientX-r.left)/r.width,zy=(e.clientY-r.top)/r.height,mn=Math.min(zx,1-zx,zy,1-zy);
    const z=mn>=0.28?'center':mn===zx?'left':mn===1-zx?'right':mn===zy?'top':'bottom';
    pdrag.t=t;pdrag.tkey=keyOf(pdrag.V,t);pdrag.z=z;showInd(t,z);
  });
  window.addEventListener('mouseup',()=>{
    if(!pdrag)return;const V=pdrag.V;
    if(pdrag.t&&pdrag.tkey&&pdrag.tkey!==pdrag.key){
      const bak=JSON.stringify(V.tree);
      try{
        V.tree=pdrag.z==='center'?swapKeys(V.tree,pdrag.key,pdrag.tkey):normalize(insertBeside(removeLeaf(V.tree,pdrag.key),pdrag.tkey,pdrag.key,pdrag.z));
        if(!valid(V.tree,V.keys,V.optional))V.tree=JSON.parse(bak);
      }catch(err){V.tree=JSON.parse(bak);}
      rebuild(V);save();
    }
    V.panel[pdrag.key].classList.remove('tile-dragging');document.body.classList.remove('reordering-active');document.body.style.userSelect='';document.body.style.cursor='';hideInd();pdrag=null;
  });
  return {mount,unmount};
}
// The desktop layout — persisted column widths, splitter drags, and the drag-to-split/swap tiler —
// has no touch equivalent and no room on a phone, so the narrow tier keeps the markup in its
// single-column stack form (BE-0072). The tier is re-applied whenever the window crosses it, not only
// at load: a page opened narrow and then widened must still tile, and vice versa (#1801).
let splittersWired=false,tiler=null;
function applyLayoutTier(){
  if(NARROW_MQ.matches){if(tiler)tiler.unmount();clearSplits();return;}
  restoreSplits();
  if(!splittersWired){initSplitters();splittersWired=true;}
  (tiler||=initTiling()).mount();
}
applyLayoutTier();
NARROW_MQ.addEventListener('change',applyLayoutTier);

// ===========================================================================
// Author tab (BE-0098) — one open scenario, three modes (Capture / Edit / Enrich)
// Unifies the former Capture (BE-0012) and Editor (BE-0013) tabs and the Enrich
// panel (BE-0014). Target / scenario / YAML / steps / Save are shared; a mode
// switcher picks what a screenshot click does. Switching mode never reloads the
// scenario or drops unsaved YAML edits — the mode-specific state is scoped to the
// one open scenario.
// ===========================================================================
(function(){
  let mode='capture';        // capture | edit | enrich
  let auInited=false;
  // Edit / Enrich state (scoped to the open scenario).
  let auSteps=[];            // [{stepId, action, fields, screenshotUrl, elementsUrl}]
  let auIdx=-1;              // currently displayed step index
  let auPath='';             // scenario file path for save
  let auTarget='';           // the target auPath was loaded from; Save writes nowhere else
  let auSaved='';            // the YAML as loaded or last saved, to tell unsaved edits apart
  let auGen=0;               // bumped on a target / config change, so late responses are dropped
  let auResolvedSel=null;    // last resolved selector from picker
  let enrichResult=null;     // last enrichment response {expect, settle, note}
  // Capture state.
  let capActive=false;
  // Edit live-session state (BE-0262): a driver booted just to pick against the current screen when
  // no run's stored screenshots exist. It shares Capture's single-session slot + per-actor ownership.
  let liveActive=false;
  // Inline validation + schema assistance (BE-0138).
  let auSchema=null;         // scenario JSON Schema, fetched once for completion / hover
  let auDiagnostics=[];      // last /api/lint findings [{line, column, message, severity}]
  let auLintTimer=null;      // debounce handle for live validation
  let auCharW=0;             // measured monospace char width, for caret ↔ pixel math
  const AU_LH=18, AU_PADX=8, AU_PADY=6;  // must match textarea.yaml line-height / padding in serve.views.css

  // ---- mode switching ----
  function setMode(m){
    // Never enter a mode this deployment cannot serve. The disabled tab below stops the click;
    // this stops every other way in — the boot default, and a switch made before the boot read
    // said capture was unavailable (#1721). Edit stands in: it is the mode Capture's own live
    // picker belongs to, and the reason says why the page landed there.
    const blocked=m==='capture'?unavailableReason('capture'):null;
    if(blocked){$('#au-status').textContent=blocked;$('#au-status').className='status';m='edit';}
    mode=m;
    document.querySelectorAll('.modetab').forEach(b=>b.classList.toggle('active',b.dataset.mode===m));
    document.querySelectorAll('#view-authoring .au-cap').forEach(e=>e.hidden=m!=='capture');
    document.querySelectorAll('#view-authoring .au-edit').forEach(e=>e.hidden=m!=='edit');
    document.querySelectorAll('#view-authoring .au-enrich').forEach(e=>e.hidden=m!=='enrich');
    document.querySelectorAll('#view-authoring .au-loadrow').forEach(e=>e.hidden=m==='capture');
    // The proposal panel belongs to Enrich; leaving the mode hides any open proposal.
    if(m!=='enrich')$('#au-enrich-panel').hidden=true;
    // A live Edit session holds the single capture slot; leaving Edit closes it so Capture's Start
    // (which boots into the same slot) isn't blocked by a stale session (BE-0262).
    if(m!=='edit'&&liveActive)auLiveStop();
    // Capture starts fresh with no saved scenario, so codegen has nothing to export there.
    if(m==='capture'){auCodegenReset();$('#au-codegen').disabled=true;}
    syncViewAddress();
  }
  on('.modetab','click',(e,el)=>setMode(el.dataset.mode));

  // Gate the two controls that need the `/api/capture/*` routes, from the boot read's capability
  // block (#1721): Capture mode, and Edit's live picker, which boots into the same session slot.
  // Disabled and carrying the server's reason rather than removed, so their absence reads as a
  // property of this deployment instead of a feature that went missing. Called both from the boot
  // read and from the tab's own lazy init, since either can be the one that happens first.
  function applyCapture(){
    const reason=unavailableReason('capture');
    const tab=document.querySelector('.modetab[data-mode="capture"]');
    if(tab){tab.disabled=Boolean(reason);tab.title=reason||'';}
    const live=$('#au-live-start');
    if(live){live.disabled=Boolean(reason);live.title=reason||'';}
    if(reason&&mode==='capture')setMode('edit');  // the boot read landed after the default was set
  }
  applyCaptureCapability=applyCapture;

  // ---- Capture mode (BE-0012): record actions by clicking on a screenshot ----
  on('input[name="au-mode"]','change',(e,el)=>{
    $('#au-type-field').hidden=el.value!=='type'||!el.checked;
  });

  function capMode(){
    const checked=document.querySelector('input[name="au-mode"]:checked');
    return checked?checked.value:'tap';
  }

  on('#au-start','click',async()=>{
    const target=$('#au-target').value;
    if(!target){$('#au-status').textContent='Select a target first.';return;}
    $('#au-status').textContent='Starting capture…';$('#au-status').className='status run';
    try{
      const r=await fetch('/api/capture/start',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target})});
      const d=await r.json();
      if(!r.ok||d.error){$('#au-status').textContent=d.error||'failed';$('#au-status').className='status ng';return;}
      capActive=true;
      $('#au-start').hidden=true;$('#au-finish').hidden=false;
      $('#au-placeholder').hidden=true;$('#au-screenshot').hidden=false;
      $('#au-screenshot').src='/api/capture/screenshot?t='+Date.now();
      $('#au-status').textContent='Click on the screenshot to capture actions.';$('#au-status').className='status ok';
      $('#au-steplist').innerHTML='';$('#au-step-count').textContent='0 steps';
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  });

  async function capMark(nx,ny){
    if(!capActive)return;
    const m=capMode();
    const body={kind:m,point:[nx,ny]};
    if(m==='type')body.text=$('#au-text').value||'';
    $('#au-status').textContent='Resolving…';$('#au-status').className='status run';
    try{
      const r=await fetch('/api/capture/mark',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify(body)});
      const d=await r.json();
      if(d.refused){$('#au-status').textContent='Refused: '+d.refused;$('#au-status').className='status ng';return;}
      if(d.ambiguity){
        const ids=d.ambiguity.map(a=>a.identifier||a.label||'?').join(', ');
        $('#au-status').textContent='Ambiguous: '+ids;$('#au-status').className='status ng';
        return;
      }
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      const sel=d.selector;
      const desc=sel.id?('#'+sel.id):(sel.label||'?');
      const li=document.createElement('li');
      li.textContent=m+' '+desc;
      if(m==='type')li.textContent+=' = "'+($('#au-text').value||'')+'"';
      $('#au-steplist').appendChild(li);
      const count=$('#au-steplist').children.length;
      $('#au-step-count').textContent=count+' step'+(count===1?'':'s');
      $('#au-feedback').hidden=false;
      $('#au-rung').textContent=d.rung;$('#au-rung').className='au-rung rung-'+d.rung;
      $('#au-sel').textContent=desc;
      $('#au-screenshot').src='/api/capture/screenshot?t='+Date.now();
      $('#au-status').textContent='Captured: '+m+' '+desc;$('#au-status').className='status ok';
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  }

  on('#au-finish','click',async()=>{
    if(!capActive||!auConfirmDiscard())return;  // a successful Finish loads the capture over the editor
    $('#au-status').textContent='Saving…';$('#au-status').className='status run';
    try{
      const r=await fetch('/api/capture/finish',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target:$('#au-target').value})});
      const d=await r.json();
      capActive=false;
      $('#au-start').hidden=false;$('#au-finish').hidden=true;
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      const path=d.path||'(unsaved)';
      $('#au-status').textContent='Saved to '+path;$('#au-status').className='status ok';
      // Flow the captured scenario into Edit mode so it can be refined without a tab switch.
      if(d.path)await auOpenSaved(d.path);
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  });

  // Load a just-captured file into Edit state: refresh the scenario dropdown, select it, load it.
  async function auOpenSaved(path){
    await auLoadScenarios();
    const opt=Array.from($('#au-scenario').options).find(o=>o.value.split('|')[0]===path);
    if(!opt){
      // The saved file didn't surface in the target's scenario list — keep the Finish success
      // visible and let the author open it from Edit, rather than silently loading a stale pick.
      $('#au-status').textContent='Saved to '+path+' — switch to Edit to refine it.';$('#au-status').className='status ok';
      return;
    }
    $('#au-scenario').value=opt.value;
    setMode('edit');
    await auLoad();
  }

  // ---- the open file: unsaved edits, and detaching it from a target ----
  function auDirty(){return $('#au-yaml').value!==auSaved;}
  function auConfirmDiscard(){return !auDirty()||confirm('Discard the unsaved YAML edits?');}
  // Forget the open file. `keepYaml` leaves the text in the editor (text no file backs, or edits the
  // author chose to keep); with no path, Save cannot write it anywhere.
  function auDetach(keepYaml){
    // A boot-time call must not wipe the status a mode switch just explained.
    const stale=auPath||$('#au-status').className==='status run';
    auGen++;auAuditSeq++;clearTimeout(auLintTimer);
    auPath='';auTarget='';auSteps=[];auIdx=-1;auResolvedSel=null;enrichResult=null;
    if(!keepYaml){$('#au-yaml').value='';auSaved='';}
    ['#au-save','#au-enrich','#au-codegen','#au-prev','#au-next'].forEach(id=>{$(id).disabled=true;});
    ['#au-enrich-panel','#au-feedback','#au-grade','#au-audit'].forEach(id=>{$(id).hidden=true;});
    auCodegenReset();
    auDiagnostics=[];auRenderProblems();auRenderGutter();auHideComplete();
    if(keepYaml&&$('#au-yaml').value)auLintSoon();
    if(stale){$('#au-status').textContent='';$('#au-status').className='status';}
    if(capActive)return;  // the step list and screenshot belong to the capture in progress
    auRenderStepList();
    $('#au-step-label').textContent='No step loaded';
    $('#au-screenshot').hidden=true;$('#au-placeholder').hidden=false;
    $('#au-placeholder').textContent='Pick a mode: Capture a new flow, or load a scenario to Edit / Enrich.';
  }
  window.addEventListener('beforeunload',e=>{
    if(auDirty()){e.preventDefault();e.returnValue='';}
  });

  authorConfirmDiscard=auConfirmDiscard;
  // The live session goes first: a reload that leaves it open holds the server's one capture slot.
authorDiscard=async()=>{if(liveActive)await auLiveStop();auDetach(false);};

  // ---- Edit mode (BE-0013): screenshot picker + structured YAML editing ----
  async function auLoadScenarios(){
    const target=$('#au-target').value;
    const files=target?await getJSON('/api/scenarios?target='+encodeURIComponent(target),[]):[];
    const opts=files.map(s=>
      (s.scenarios||[]).map(sc=>`<option value="${esc(s.path)}|${esc(sc.name)}">${esc(s.file)} — ${esc(sc.name)}</option>`)
    ).flat().join('');
    $('#au-scenario').innerHTML=opts||'<option value="">—</option>';
    await auLoadRuns();
  }

  async function auLoadRuns(){
    // Scope the picker to the selected scenario (BE-0262): a run for another scenario can't feed
    // the picker (its step ids won't line up), so listing it only invites a silent mismatch.
    const scnName=($('#au-scenario').value||'').split('|')[1]||'';
    const url=scnName?'/api/runs?scenario='+encodeURIComponent(scnName):'/api/runs';
    const runs=await getJSON(url,[]);
    const opts=runs.map(r=>{
      const label=r.id+' '+{passed:'✓',cancelled:'⊘ cancelled',failed:'✗'}[runVerdict(r)];
      return `<option value="${esc(r.id)}">${esc(label)}</option>`;
    }).join('');
    $('#au-run').innerHTML=opts||'<option value="">—</option>';
  }

  function auStepLabel(s){
    const a=s.action||'?';
    const f=s.fields||{};
    if(a==='tap'||a==='doubleTap'||a==='longPress'){
      const sel=f.id?('#'+f.id):(f.label||'?');
      return a+' '+sel;
    }
    if(a==='type'){
      const into=f.into||{};
      const sel=into.id?('#'+into.id):(into.label||'?');
      return 'type '+sel+' = "'+(f.text||'')+'"';
    }
    if(a==='wait')return 'wait';
    if(a==='sleep')return 'sleep '+(f.seconds??'?')+'s — '+(f.reason||'');
    if(a==='assert')return 'assert';
    return a;
  }

  async function auLoad(){
    const combo=$('#au-scenario').value;
    if(!combo){$('#au-status').textContent='Select a scenario.';return;}
    const [path,scnName]=combo.split('|');
    const target=$('#au-target').value;
    const runId=$('#au-run').value;
    const gen=auGen;
    $('#au-status').textContent='Loading…';$('#au-status').className='status run';
    try{
      let url='/api/scenario?target='+encodeURIComponent(target)+'&path='+encodeURIComponent(path);
      if(runId)url+='&runId='+encodeURIComponent(runId)+'&scenario='+encodeURIComponent(scnName);
      const r=await fetch(url);
      const d=await r.json();
      if(gen!==auGen)return;
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      auPath=path;auTarget=target;
      $('#au-yaml').value=d.yaml||'';
      auSaved=$('#au-yaml').value;
      $('#au-save').disabled=false;
      auRenderGutter();auLint();
      auSteps=d.steps||[];
      auRenderStepList();
      if(auSteps.length>0){auShowStep(0);}
      else{auIdx=-1;$('#au-placeholder').hidden=false;$('#au-placeholder').textContent=runId?'No steps in this run.':'No run selected — edit YAML directly.';$('#au-screenshot').hidden=true;$('#au-feedback').hidden=true;$('#au-prev').disabled=true;$('#au-next').disabled=true;$('#au-step-label').textContent='No steps';}
      const msg=auSteps.length?auSteps.length+' step'+(auSteps.length===1?'':'s')+' loaded':'YAML loaded (no run selected)';
      $('#au-status').textContent=msg;$('#au-status').className='status ok';
      $('#au-enrich').disabled=false;
      $('#au-codegen').disabled=false;
      $('#au-enrich-panel').hidden=true;
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  }

  function auRenderStepList(){
    const ol=$('#au-steplist');ol.innerHTML='';
    auSteps.forEach((s,i)=>{
      const li=document.createElement('li');
      li.textContent=(i+1)+'. '+auStepLabel(s);
      li.dataset.i=i;
      ol.appendChild(li);
    });
    $('#au-step-count').textContent=auSteps.length+' step'+(auSteps.length===1?'':'s');
  }

  function auShowStep(idx){
    if(idx<0||idx>=auSteps.length)return;
    auIdx=idx;
    // A resolve still out belongs to the step being left, and may never answer.
    if($('#au-status').textContent==='Resolving…'){$('#au-status').textContent='';$('#au-status').className='status';}
    const s=auSteps[idx];
    document.querySelectorAll('#au-steplist li').forEach((li,i)=>li.classList.toggle('active',i===idx));
    $('#au-prev').disabled=idx===0;
    $('#au-next').disabled=idx===auSteps.length-1;
    $('#au-step-label').textContent='Step '+(idx+1)+' / '+auSteps.length;
    if(liveActive){
      // A live session backs every step with the one current screenshot; keep it as steps change.
      $('#au-screenshot').hidden=false;$('#au-placeholder').hidden=true;
    }else if(s.screenshotUrl){
      $('#au-screenshot').src=s.screenshotUrl;
      $('#au-screenshot').hidden=false;$('#au-placeholder').hidden=true;
    }else{
      // No run screenshot and no live session — state how to get a picker rather than sit inert
      // (BE-0262). Where this deployment cannot serve a live session, the button is disabled, so
      // say why instead of pointing at it (issue 1721).
      $('#au-screenshot').hidden=true;$('#au-placeholder').hidden=false;
      const noLive=unavailableReason('capture');
      $('#au-placeholder').textContent=$('#au-run').value
        ?s.screenshotUnpaired
          // The step has an image, withheld on purpose: it and the element tree describe different
          // screens, so every click would resolve to an element that was never at those pixels.
          ?'This step\u2019s screenshot and element tree describe different screens, so picking is unavailable.'
          :'No screenshot for this step.'
        :noLive
          ?'No run selected — load a run with stored screenshots to pick elements. '+noLive
          :'No run selected — click “Start live session” to pick elements on the current screen.';
    }
    $('#au-feedback').hidden=true;
    auResolvedSel=null;
  }

  const resolveTurn=latest();
  async function editResolve(nx,ny){
    if(auIdx<0||auIdx>=auSteps.length)return;
    $('#au-status').textContent='Resolving…';$('#au-status').className='status run';
    // The answer belongs to this click, on this step, against this screen. A later click replaces
    // it; a change of step or of live session leaves it with nothing to apply to.
    const current=resolveTurn(),s=auSteps[auIdx],live=liveActive;
    const stale=()=>{
      if(!current())return true;
      if(auSteps[auIdx]===s&&liveActive===live)return false;
      if($('#au-status').textContent==='Resolving…'){$('#au-status').textContent='';$('#au-status').className='status';}
      return true;
    };
    try{
      let d;
      if(liveActive){
        // Live session: resolve against the current on-device tree, no run required (BE-0262).
        const r=await fetch('/api/capture/resolve',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({point:[nx,ny]})});
        d=await r.json();
      }else{
        // Run-backed: resolve against the selected run's stored element tree for this step.
        const r=await fetch('/api/scenario/resolve',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({target:$('#au-target').value,runId:$('#au-run').value,stepId:s.stepId,point:[nx,ny]})});
        d=await r.json();
      }
      if(stale())return;
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      if(d.refused){$('#au-status').textContent=d.refused;$('#au-status').className='status ng';$('#au-feedback').hidden=true;auResolvedSel=null;return;}
      // The two resolvers report ambiguity differently: run-backed gives {ambiguous, candidates},
      // the live one an {ambiguity:[…]} list. Surface either; both still return a selector to Apply.
      if(d.ambiguous){
        $('#au-status').textContent='Ambiguous: '+d.candidates+' elements share this selector. Narrow with within/index.';
        $('#au-status').className='status ng';
      }else if(d.ambiguity){
        const ids=d.ambiguity.map(a=>a.identifier||a.label||'?').join(', ');
        $('#au-status').textContent='Ambiguous: '+ids+'. Narrow with within/index.';
        $('#au-status').className='status ng';
      }else{
        $('#au-status').textContent='Resolved — click Apply to update the YAML';$('#au-status').className='status ok';
      }
      auResolvedSel=d.selector;
      const desc=d.selector.id?('#'+d.selector.id):(d.selector.label||'?');
      $('#au-feedback').hidden=false;
      $('#au-rung').textContent=d.rung;$('#au-rung').className='au-rung rung-'+d.rung;
      $('#au-sel').textContent=desc;
    }catch(e){if(!stale()){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}}
  }

  // ---- Edit live session (BE-0262): boot a driver to pick against the current screen ----
  // Reuses Capture's endpoints and single-session slot: Start boots a driver + takes a screenshot,
  // a screenshot click resolves live (editResolve above), and Stop/close tears the session down
  // without saving. This gives Edit a working picker on a scenario that has never run.
  async function auLiveStart(){
    const target=$('#au-target').value;
    if(!target){$('#au-status').textContent='Select a target first.';$('#au-status').className='status ng';return;}
    $('#au-status').textContent='Starting live session…';$('#au-status').className='status run';
    try{
      const r=await fetch('/api/capture/start',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target})});
      const d=await r.json();
      if(!r.ok||d.error){$('#au-status').textContent=d.error||'failed';$('#au-status').className='status ng';return;}
      liveActive=true;
      $('#au-live-start').hidden=true;$('#au-live-stop').hidden=false;
      $('#au-placeholder').hidden=true;$('#au-screenshot').hidden=false;
      $('#au-screenshot').src='/api/capture/screenshot?t='+Date.now();
      $('#au-status').textContent='Live session — click the screenshot to pick a selector for the current step.';$('#au-status').className='status ok';
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  }
  async function auLiveStop(){
    if(!liveActive)return;
    liveActive=false;
    $('#au-live-start').hidden=false;$('#au-live-stop').hidden=true;
    // Best-effort teardown: the session is already dropped client-side, so a failed close (already
    // gone / network) just leaves the server to time the driver out rather than blocking the UI.
    try{await fetch('/api/capture/close',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});}
    catch(e){/* ignore */}
    // Fall back to the current step's own screen (a run screenshot, or the no-session prompt).
    if(auIdx>=0)auShowStep(auIdx);
  }

  // Shared screenshot click — routed by the active mode.
  on('#au-screenshot','click',(e)=>{
    const rect=e.target.getBoundingClientRect();
    const nx=(e.clientX-rect.left)/rect.width;
    const ny=(e.clientY-rect.top)/rect.height;
    if(mode==='capture')capMark(nx,ny);
    else if(mode==='edit')editResolve(nx,ny);
    else{$('#au-status').textContent='Clicking the screenshot does nothing in Enrich mode — switch to Capture or Edit to pick elements.';$('#au-status').className='status';}
  });

  // Apply: write the resolved selector into the current step. The backend parses the YAML, sets the
  // selector on the located step through the scenario model, and returns the round-tripped file
  // (BE-0261) — the serializer owns quoting and the browser no longer scans lines by prefix.
  on('#au-apply','click',async()=>{
    if(!auResolvedSel||auIdx<0)return;
    const s=auSteps[auIdx];
    const combo=$('#au-scenario').value;
    const scnName=combo?(combo.split('|')[1]||''):'';
    const gen=auGen;
    try{
      const r=await fetch('/api/scenario/apply-selector',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({yaml:$('#au-yaml').value,scenario:scnName,stepIndex:auIdx,selector:auResolvedSel})});
      const d=await r.json();
      if(gen!==auGen)return;
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      $('#au-yaml').value=d.yaml;
      auRenderGutter();auLintSoon();
      // Reflect the new selector in the in-memory step + list label.
      if((s.action||'')==='type'){s.fields={into:auResolvedSel,text:(s.fields&&s.fields.text)||''};}
      else{s.fields=auResolvedSel;}
      auRenderStepList();
      document.querySelectorAll('#au-steplist li').forEach((li,j)=>li.classList.toggle('active',j===auIdx));
      const desc=auResolvedSel.id?('#'+auResolvedSel.id):(auResolvedSel.label||'?');
      $('#au-status').textContent='Applied '+desc+' to step '+(auIdx+1);$('#au-status').className='status ok';
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  });

  // ---- Inline validation + schema assistance (BE-0138) ----
  // Static and AI-free: /api/lint and /api/schema wrap the same validators the CLI runs.

  function auMeasureChar(){
    // Width of one monospace glyph, for mapping caret column ↔ pixel x.
    const span=document.createElement('span');
    span.style.cssText='position:absolute;visibility:hidden;white-space:pre;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px';
    span.textContent='0'.repeat(20);document.body.appendChild(span);
    auCharW=span.getBoundingClientRect().width/20;span.remove();
  }

  function auGutterSync(){
    $('#au-gutter-inner').style.transform='translateY('+(-$('#au-yaml').scrollTop)+'px)';
  }

  function auRenderGutter(){
    const ta=$('#au-yaml');
    const n=Math.max(1,ta.value.split('\n').length);
    const errLines=new Set(auDiagnostics.filter(d=>d.line).map(d=>d.line));
    let html='';
    for(let i=1;i<=n;i++){html+='<div class="gl'+(errLines.has(i)?' err':'')+'">'+i+'</div>';}
    $('#au-gutter-inner').innerHTML=html;
    auGutterSync();
  }

  function auJumpToLine(line){
    const ta=$('#au-yaml');
    const lines=ta.value.split('\n');
    let start=0;for(let i=0;i<line-1&&i<lines.length;i++){start+=lines[i].length+1;}
    const end=start+(lines[line-1]?lines[line-1].length:0);
    ta.focus();ta.setSelectionRange(start,end);
    ta.scrollTop=Math.max(0,(line-1)*AU_LH-ta.clientHeight/2);
    auGutterSync();
  }

  function auRenderProblems(){
    const box=$('#au-problems');
    if(!auDiagnostics.length){box.hidden=true;box.innerHTML='';return;}
    box.hidden=false;
    box.innerHTML='<div class="au-problems-head">'+auDiagnostics.length+' problem'+(auDiagnostics.length===1?'':'s')+'</div>'+
      auDiagnostics.map((d,i)=>'<div class="au-problem" data-i="'+i+'">'+
        (d.line?'<span class="pl">L'+d.line+(d.column?':'+d.column:'')+'</span>':'<span class="pl pl-none">—</span>')+
        '<span class="pm">'+esc(d.message)+'</span></div>').join('');
  }

  async function auLint(){
    // Fail loudly: if validation is unavailable (network / non-2xx / bad body), surface an
    // unanchored diagnostic rather than clearing findings — a "clean" editor must mean "validated
    // clean", not "couldn't validate".
    const gen=auGen;
    try{
      const r=await fetch('/api/lint',{method:'POST',headers:{'Content-Type':'application/json'},
        // The selected target adds the checks `bajutsu lint --config --target` runs (BE-0467).
        body:JSON.stringify({yaml:$('#au-yaml').value,target:$('#au-target').value,path:auPath})});
      if(!r.ok)throw new Error('/api/lint returned '+r.status);
      const d=await r.json();
      if(!Array.isArray(d.diagnostics))throw new Error('unexpected response');
      if(gen!==auGen)return;
      auDiagnostics=d.diagnostics;
    }catch(e){
      if(gen!==auGen)return;
      auDiagnostics=[{line:null,column:null,message:'Inline validation unavailable ('+e+')',severity:'error'}];
    }
    auRenderGutter();auRenderProblems();
    auAudit();  // re-grade determinism on the same live YAML lint just validated (BE-0145)
  }

  function auLintSoon(){clearTimeout(auLintTimer);auLintTimer=setTimeout(auLint,400);}

  // ---- Determinism audit (BE-0145): surface the static stability score inline ----
  // Read-only, AI-free: /api/audit wraps the same static audit the CLI runs (bajutsu/analysis/audit/_functions.py). It
  // grades the live YAML, so it rides alongside lint (auLint calls it) rather than on its own timer.
  // Since it fires on every debounced edit, a sequence guard drops a stale response so an older
  // audit can't overwrite (or clear) the badge/findings for newer YAML.
  let auAuditSeq=0;
  async function auAudit(){
    const seq=++auAuditSeq;
    try{
      const r=await fetch('/api/audit',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({yaml:$('#au-yaml').value})});
      if(!r.ok)throw new Error('/api/audit returned '+r.status);
      const d=await r.json();
      if(seq!==auAuditSeq)return;  // a newer edit superseded this response
      if(!d.ok||!Array.isArray(d.reports))throw new Error('unexpected response');
      renderGradeBadge($('#au-grade'),d.reports);
      auRenderFindings(d.reports);
    }catch(e){
      // The audit is advisory, and lint already flags a broken scenario loudly, so a failed audit
      // just clears its badge rather than raising a second alarm — but only if it is still current.
      if(seq!==auAuditSeq)return;
      $('#au-grade').hidden=true;$('#au-audit').hidden=true;
    }
  }

  function auRenderFindings(reports){
    const box=$('#au-audit');
    const multi=reports.length>1;
    const findings=[];
    reports.forEach(r=>(r.findings||[]).forEach(f=>
      findings.push((multi?r.scenario+': ':'')+f.where+' — '+f.detail)));
    if(!findings.length){box.hidden=true;box.innerHTML='';return;}
    box.hidden=false;
    box.innerHTML='<div class="au-audit-head">'+findings.length+' determinism finding'+(findings.length===1?'':'s')+'</div>'+
      findings.map(t=>'<div class="au-finding">'+esc(t)+'</div>').join('');
  }

  // ---- schema-driven completion / hover ----
  let auSchemaKeyMap=null;   // memoized {name: description}; the schema is fetched once and immutable
  function auSchemaKeys(){
    // {name: description} for every property across the schema's defs — the grammar's key set.
    // Cached: auHover calls this on every mousemove, so the deep walk must not repeat per event.
    if(auSchemaKeyMap)return auSchemaKeyMap;
    if(!auSchema)return {};
    const out={};
    // The map is keyed by bare property name, so a name several defs declare (`headers`, `name`)
    // would show whichever def the walk reached first. A name two defs describe differently is
    // blanked (`null`, sticky), so hover shows nothing rather than another model's meaning; a def
    // that describes nothing never displaces another def's description.
    (function walk(node){
      if(!node||typeof node!=='object')return;
      if(node.properties){for(const k in node.properties){const v=node.properties[k];const d=(v&&v.description)||'';if(!(k in out))out[k]=d;else if(d&&out[k]!==null&&out[k]!==d)out[k]=out[k]?null:d;}}
      for(const key in node){const v=node[key];if(v&&typeof v==='object')walk(v);}
    })(auSchema);
    auSchemaKeyMap=out;
    return out;
  }

  function auCaretLineCol(){
    const before=$('#au-yaml').value.slice(0,$('#au-yaml').selectionStart).split('\n');
    return {line:before.length,col:before[before.length-1].length};
  }

  let auCompItems=[], auCompSel=0, auCompToken='';
  function auHideComplete(){$('#au-complete').hidden=true;auCompItems=[];}

  function auShowComplete(){
    if(!auCharW)auMeasureChar();
    const ta=$('#au-yaml'), pos=auCaretLineCol();
    const lineText=ta.value.split('\n')[pos.line-1]||'';
    auCompToken=(lineText.slice(0,pos.col).match(/[\w.-]*$/)||[''])[0];
    const keys=auSchemaKeys();
    auCompItems=Object.keys(keys).filter(k=>k.startsWith(auCompToken)&&k!==auCompToken).sort().slice(0,12);
    if(!auCompItems.length){auHideComplete();return;}
    auCompSel=0;
    const box=$('#au-complete');
    // Offsets are relative to .yamledit (the popup's offset parent), so add the textarea's own
    // offset within it — the line-number gutter sits to its left.
    box.style.left=(ta.offsetLeft+Math.max(0,AU_PADX+(pos.col*auCharW)-ta.scrollLeft))+'px';
    box.style.top=(ta.offsetTop+AU_PADY+(pos.line*AU_LH)-ta.scrollTop)+'px';
    auRenderComplete(keys);
    box.hidden=false;
  }

  function auRenderComplete(keys){
    $('#au-complete').innerHTML=auCompItems.map((k,i)=>
      '<div class="ci'+(i===auCompSel?' sel':'')+'" data-k="'+esc(k)+'" title="'+esc(keys[k]||'')+'">'+esc(k)+'</div>').join('');
  }

  function auAcceptComplete(key){
    const ta=$('#au-yaml'), idx=ta.selectionStart;
    const start=idx-auCompToken.length;
    ta.value=ta.value.slice(0,start)+key+ta.value.slice(idx);
    const caret=start+key.length;ta.setSelectionRange(caret,caret);
    auHideComplete();ta.focus();
    $('#au-save').disabled=false;auRenderGutter();auLintSoon();
  }

  function auHover(e){
    const box=$('#au-hover');
    if(!auCharW)auMeasureChar();
    const ta=$('#au-yaml'), rect=ta.getBoundingClientRect();
    const y=e.clientY-rect.top+ta.scrollTop-AU_PADY, x=e.clientX-rect.left+ta.scrollLeft-AU_PADX;
    const lines=ta.value.split('\n'), li=Math.floor(y/AU_LH);
    if(x<0||li<0||li>=lines.length){box.hidden=true;return;}
    const col=Math.round(x/auCharW), text=lines[li];
    const tok=(text.slice(0,col).match(/[\w.-]*$/)||[''])[0]+(text.slice(col).match(/^[\w.-]*/)||[''])[0];
    const keys=auSchemaKeys();
    if(!tok||!(tok in keys)||!keys[tok]){box.hidden=true;return;}
    box.innerHTML='<span class="hk">'+esc(tok)+'</span> — '+esc(keys[tok]);
    // Position within .yamledit (offset parent): add the textarea's offset past the gutter.
    box.style.left=(ta.offsetLeft+Math.min(e.clientX-rect.left+8,ta.clientWidth-40))+'px';
    box.style.top=(ta.offsetTop+e.clientY-rect.top+18)+'px';
    box.hidden=false;
  }

  // Save.
  on('#au-save','click',async()=>{
    if(!auPath){$('#au-status').textContent='Nothing to save yet — capture a flow or load a scenario first.';$('#au-status').className='status ng';return;}
    const target=$('#au-target').value;
    if(target!==auTarget){$('#au-status').textContent='This file was loaded from another target — load it again before saving.';$('#au-status').className='status ng';return;}
    const yaml=$('#au-yaml').value;
    const gen=auGen;
    $('#au-save').disabled=true;
    $('#au-status').textContent='Saving…';$('#au-status').className='status run';
    try{
      const r=await fetch('/api/scenario',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target:target,path:auPath,yaml:yaml})});
      const d=await r.json();
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';}
      else{if(gen===auGen)auSaved=yaml;$('#au-status').textContent='Saved ✓';$('#au-status').className='status ok';}
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
    if(gen===auGen)$('#au-save').disabled=false;
  });

  // ---- Enrich mode (BE-0014): propose assertions over the open scenario ----
  function enrichAssertionLabel(a){
    if(a.exists){
      const sel=a.exists.sel||{};
      const id=sel.id?'#'+sel.id:(sel.label||'?');
      return (a.exists.negate?'notExists':'exists')+' '+id;
    }
    if(a.value){
      const sel=a.value.sel||{};
      const id=sel.id?'#'+sel.id:(sel.label||'?');
      return 'value '+id+' equals "'+a.value.equals+'"';
    }
    if(a.label){
      const sel=a.label.sel||{};
      const id=sel.id?'#'+sel.id:(sel.label||'?');
      return 'label '+id+' contains "'+(a.label.contains||'')+'"';
    }
    return JSON.stringify(a);
  }

  function enrichRender(data){
    enrichResult=data;
    const list=$('#au-enrich-list');list.innerHTML='';
    (data.expect||[]).forEach(a=>{
      const li=document.createElement('li');
      li.innerHTML='<span class="enrich-check">✓</span>'+esc(enrichAssertionLabel(a));
      list.appendChild(li);
    });
    if(data.settle){
      const li=document.createElement('li');
      const w=data.settle.wait||{};
      const sel=w['for']||{};
      const id=sel.id?'#'+sel.id:(sel.label||'?');
      li.innerHTML='<span class="enrich-check">⏳</span>settle wait for '+esc(id);
      list.appendChild(li);
    }
    $('#au-enrich-note').textContent=data.note||'';
    $('#au-enrich-panel').hidden=false;
  }

  // Accept: insert the proposed assertions and settle wait. The backend appends the settle wait to
  // the scenario's steps and replaces its expect block through the model + serializer, splicing at a
  // parser-identified span so comments and unrelated scenarios survive (BE-0261) — no line-hunting.
  async function enrichApply(){
    if(!enrichResult)return;
    const combo=$('#au-scenario').value;
    if(!combo)return;
    const scnName=combo.split('|')[1]||'';
    const gen=auGen;
    try{
      const r=await fetch('/api/scenario/enrich-apply',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({yaml:$('#au-yaml').value,scenario:scnName,expect:enrichResult.expect||[],settle:enrichResult.settle||null})});
      const d=await r.json();
      if(gen!==auGen)return;
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      $('#au-yaml').value=d.yaml;
      auRenderGutter();auLintSoon();
      $('#au-save').disabled=false;
      $('#au-enrich-panel').hidden=true;
      enrichResult=null;
      $('#au-status').textContent='Assertions applied — review and Save';$('#au-status').className='status ok';
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
  }

  on('#au-enrich','click',async()=>{
    const combo=$('#au-scenario').value;
    if(!combo){$('#au-status').textContent='Load a scenario first.';return;}
    const [path,scnName]=combo.split('|');
    const target=$('#au-target').value;
    $('#au-enrich').disabled=true;
    $('#au-enrich-panel').hidden=true;
    $('#au-status').textContent='Enriching — replaying steps and proposing assertions…';$('#au-status').className='status run';
    const gen=auGen;
    try{
      const r=await fetch('/api/enrich',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target:target,scenario:path,name:scnName})});
      const d=await r.json();
      if(gen!==auGen)return;
      if(d.error){$('#au-status').textContent=d.error;$('#au-status').className='status ng';return;}
      const count=(d.expect||[]).length;
      $('#au-status').textContent=count+' assertion'+(count===1?'':'s')+' proposed';$('#au-status').className='status ok';
      enrichRender(d);
    }catch(e){$('#au-status').textContent=String(e);$('#au-status').className='status ng';}
    finally{if(gen===auGen)$('#au-enrich').disabled=false;}
  });

  on('#au-enrich-accept','click',enrichApply);
  on('#au-enrich-dismiss','click',()=>{
    $('#au-enrich-panel').hidden=true;enrichResult=null;
    $('#au-status').textContent='Enrichment dismissed';$('#au-status').className='status';
  });

  // ---- codegen (BE-0137): export the scenario as a native test ----
  // Reuse the shared codegen wiring (see makeCodegen); the Author scenario select carries "path|name",
  // and codegen works on the file, so hand it the path. `sync`/`reset` are driven by the Author's own
  // scenario / target / YAML events below.
  const authorCodegen=makeCodegen({...CODEGEN_IDS('au'),status:'#au-status'},'#au-target',
    ()=>{const c=$('#au-scenario').value;return c?c.split('|')[0]:'';});
  const auSyncEmit=authorCodegen.sync, auCodegenReset=authorCodegen.reset;

  // The rendered rows: step list, problems, and completion items dispatch here.
  on('#au-steplist li','click',(e,el)=>auShowStep(+el.dataset.i));
  on('#au-problems .au-problem','click',(e,el)=>{const d=auDiagnostics[+el.dataset.i];if(d&&d.line)auJumpToLine(d.line);});
  on('#au-complete .ci','mousedown',(e,el)=>{e.preventDefault();auAcceptComplete(el.dataset.k);});
  // Nav buttons.
  on('#au-prev','click',()=>{if(auIdx>0)auShowStep(auIdx-1);});
  on('#au-next','click',()=>{if(auIdx<auSteps.length-1)auShowStep(auIdx+1);});
  // Load button.
  on('#au-load','click',()=>{if(auConfirmDiscard())auLoad();});
  // Live Edit session controls (BE-0262).
  on('#au-live-start','click',auLiveStart);
  on('#au-live-stop','click',auLiveStop);
  // Picking a different scenario invalidates any open generation — drop it so Copy/Download can't
  // export the previous scenario's file — and re-scopes the run picker to the new scenario (BE-0262).
  on('#au-scenario','change',()=>{auCodegenReset();auLoadRuns();});
  // Target change reloads scenarios and re-picks the emit valid for the new backend; any open
  // codegen result is for the old target, so drop it rather than let Copy/Download export a stale file.
  // A live session is bound to the old target's driver, so close it too (BE-0262).
  // The open file belongs to the previous target, so it is dropped (after asking, if edited).
  on('#au-target','change',()=>{
    if(auPath&&!auConfirmDiscard()){
      $('#au-target').value=auTarget;syncPlatform('#panel-author','#au-target');auSyncEmit();return;
    }
    if(liveActive)auLiveStop();
    auDetach(!auPath);
    auLoadScenarios();auSyncEmit();
  });
  // YAML textarea edits enable save and re-validate (BE-0138): gutter updates instantly, lint debounced.
  on('#au-yaml','input',()=>{
    $('#au-save').disabled=false;auRenderGutter();auLintSoon();
    if(!$('#au-complete').hidden)auShowComplete();
    // Editing the YAML makes any generated code stale (codegen ran against the saved scenario).
    auCodegenReset();
  });
  on('#au-yaml','scroll',()=>{auGutterSync();auHideComplete();});
  on('#au-yaml','focusout',()=>{auHideComplete();$('#au-hover').hidden=true;});
  on('#au-yaml','mousemove',auHover);
  on('#au-yaml','mouseout',()=>{$('#au-hover').hidden=true;});
  // Completion: Ctrl/Cmd+Space opens; arrows/Enter/Tab drive it while open; Escape closes.
  on('#au-yaml','keydown',e=>{
    if((e.ctrlKey||e.metaKey)&&e.code==='Space'){e.preventDefault();auShowComplete();return;}
    if($('#au-complete').hidden)return;
    if(e.key==='Escape'){e.preventDefault();auHideComplete();}
    else if(e.key==='ArrowDown'){e.preventDefault();auCompSel=(auCompSel+1)%auCompItems.length;auRenderComplete(auSchemaKeys());}
    else if(e.key==='ArrowUp'){e.preventDefault();auCompSel=(auCompSel-1+auCompItems.length)%auCompItems.length;auRenderComplete(auSchemaKeys());}
    else if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();auAcceptComplete(auCompItems[auCompSel]);}
  });
  // Fetch the scenario schema once, for completion / hover.
  fetch('/api/schema').then(r=>r.ok?r.json():null).then(s=>{auSchema=s;}).catch(()=>{});

  // Called by showView('authoring') — lazy init: default to Capture mode and load scenarios.
  authorInit=function(){
    if(auInited)return;
    auInited=true;
    setMode('capture');  // self-correcting: falls back to Edit where capture is unavailable (#1721)
    applyCapture();
    auLoadScenarios();
    auSyncEmit();
  };
  // The evidence library's "Open in Author" (BE-0554): load the run's scenario in Edit mode against
  // that run's evidence, and show the chosen step. A step outside the main list (setup, cleanup)
  // has no row in the editor, so it opens on the first step.
  authorOpenAt=async function({target,scenario,runId,step}){
    showView('authoring');
    if(!auConfirmDiscard())return;
    if(liveActive)auLiveStop();  // the target may change below without a change event
    auDetach(false);
    if(target&&[...$('#au-target').options].some(o=>o.value===target))$('#au-target').value=target;
    await auLoadScenarios();
    const opt=[...$('#au-scenario').options].find(o=>o.value.split('|')[1]===scenario);
    if(!opt){
      $('#au-status').textContent=`Scenario "${scenario}" is not among this target's scenarios.`;$('#au-status').className='status ng';
      return;
    }
    $('#au-scenario').value=opt.value;
    await auLoadRuns();
    if(runId&&[...$('#au-run').options].some(o=>o.value===runId))$('#au-run').value=runId;
    setMode('edit');
    await auLoad();
    const m=/^main-(\d+)$/.exec(step||'');
    if(m&&+m[1]<auSteps.length)auShowStep(+m[1]);
  };
  // Called by loadShared() once a newly bound config's targets arrive. The open file came from the
  // previous config, so it is dropped even where the new one has a target of the same name.
  authorRefresh=function(){
    if(!auInited)return;  // authorInit loads everything on first visit
    if(liveActive)auLiveStop();
    auDetach(!auPath||(auDirty()&&!confirm('The config changed, so this file can no longer be saved here. Discard the unsaved YAML edits? Cancel keeps the text so you can copy it.')));
    auLoadScenarios();
    auSyncEmit();
  };
})();

// Registered in core's sectionHooks (BE-0560 unit 4): core's showView / loadShared / loadConfig
// and panels dispatch to these at runtime. This sits above the boot block because the boot
// dispatches synchronously: ?tab=authoring reaches hook('authorInit')() in showView before the
// module body ends, so a registration left at the end would throw out of the boot and the page
// would load with no config, no targets, and no version. The delegating wrappers read the lets
// at call time, so registering here — right after the IIFE assigned them — loses nothing.
registerHooks({syncPlatform, replayCodegen,
  authorInit:(...a)=>authorInit(...a), authorRefresh:(...a)=>authorRefresh(...a),
  applyCaptureCapability:(...a)=>applyCaptureCapability(...a), authorOpenAt:(...a)=>authorOpenAt(...a),
  authorConfirmDiscard:()=>authorConfirmDiscard(), authorDiscard:()=>authorDiscard()});

// Attach the delegated listeners the registrations above dispatch through. The listeners
// cover the fixed type list and read the registrations live, so this call's position only
// needs to follow the roots existing, not every registration.
initAuthorDelegation();

initAppearance();
// A sign-in that went through GitHub lands on a bare `/`; put back the query it left with (BE-0544)
// before anything below reads it.
const _returnQuery=takeReturnQuery(()=>sessionStorage,location);
if(_returnQuery)history.replaceState(null,'','/'+_returnQuery);
const _bootSearch=location.search;  // read below, after showView('evidence') has written its own address
const _shared=parseShareQuery(location.search);
const _collection=parseCollectionQuery(location.search);
if(_shared||_collection)holdShareAddress(location.search);
// Stats drilldown (BE-0241) and run-set links (BE-0465) still arrive as /?tab=history&runs=…&label=…
// or &group=…, the address the Replay History list answered before the library absorbed it. They now
// narrow the library to the linked runs. getAll (not get().split(',')): each id is its own runs=
// param, so a run id containing a comma survives. A `group` the id check rejects must not fall through
// to the unfiltered library, which the viewer would read as the run-set's, so the raw value is kept
// and its read fails into the error state.
(function(){
  const q=new URLSearchParams(location.search);
  if(q.get('tab')!=='history')return;
  const rawGroup=q.get('group'),group=parseGroupQuery(location.search);
  if(rawGroup)setDrilldown({group:group||rawGroup});
  else setDrilldown({ids:q.getAll('runs'),label:q.get('label')||''});
})();
// The Web UI opens on the evidence library (BE-0554), which reads past runs with no config bound, so
// the boot never opens the config dialog; a view that needs a config asks for one when entered.
showView('evidence');
// An address that names Settings or Admin (?tab=settings&section=ai) opens that screen over the
// library, so the screen's Back lands on the library.
const _screen=parseScreenQuery(_bootSearch);
if(_screen)openScreen(_screen.screen,_screen.section,{push:false,detail:!!_screen.section});
// An address that names a daily view (?tab=run&section=crawl, ?tab=insights&section=usage, ?tab=authoring
// &mode=edit, ?tab=evidence&kind=crawls, ?tab=trash) opens it. A share link or a run-set link has
// its own handling above and below, so it is left alone.
else if(!_shared){
  const v=parseViewQuery(_bootSearch);
  if(v){
    // A hidden entry (Comparison, until two targets exist) is not offered, so the group opens on its first.
    const entry=v.view&&document.querySelector('[data-group] [data-view="'+v.view+'"]');
    if(v.view==='evidence'){if(v.kind)showKind(v.kind);}
    else if(v.view&&!(entry&&entry.hidden))showView(v.view);
    else showView(v.tab);
    if(v.mode)document.querySelector('.modetab[data-mode="'+v.mode+'"]')?.click();
  }
}
const _booted=loadConfig({skipOpenFs:true});
// Following waits for the boot read, which says what org this session acts as.
if(_shared)_booted.then(()=>followShareLink(_shared));
else if(_collection)_booted.then(()=>followCollectionLink(_collection));
loadVersion();
loadLabels();
// The orgs probe is no longer booted here: it needs the capability block to know whether this
// deployment has orgs to administer at all, so loadConfig fires it once that has arrived (#1721).
refreshAiAvailability();
loadSims();

export {syncPlatform, replayCodegen, authorInit, authorRefresh, applyCaptureCapability, authorOpenAt};
