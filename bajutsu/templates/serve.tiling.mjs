// serve.tiling.mjs — the desktop layout: gutter splitters, the drag-to-split/swap tiler, and the
// narrow-tier switch between them and the single-column markup. Nothing runs on import: the entry
// module calls initLayout() once the sections have bound their controls.
import {state} from './serve.core.mjs';
import {NARROW_MQ, prefersReducedMotion, motionOff} from './serve.theme.mjs';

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

// The layout tree: pure operations on the leaf / split nodes described above.
const leaves=n=>typeof n==='string'?[n]:n.k.flatMap(leaves);
// A tree is valid when its leaves are unique, all known panels, and include every REQUIRED panel.
// Optional panels (e.g. Record's Run-result) may be absent — so hiding one keeps the tree valid.
const valid=(t,keys,optional=[])=>{try{const l=leaves(t);const req=keys.filter(k=>!optional.includes(k));return new Set(l).size===l.length&&l.every(k=>keys.includes(k))&&req.every(k=>l.includes(k));}catch(e){return false;}};
// Each leaf's weight share (integer %) within its parent split, mirrored into a visually-hidden
// readout on the panel so a scenario can assert the layout numerically (the web backend reads no
// geometry, only the accessibility tree). It reflects node.s — the very weights a resize mutates —
// so a divider drag that wrongly disturbs a non-adjacent panel shows up as a changed readout.
function shareInto(node,out){
  if(typeof node==='string')return;
  const sum=node.s.reduce((a,b)=>a+(+b||0),0)||1;
  node.k.forEach((kid,i)=>{if(typeof kid==='string')out[kid]=Math.round(100*(+node.s[i]||0)/sum);else shareInto(kid,out);});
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

function initTiling(){
  // Bumped when the default layouts change, so a saved layout from before the left-list navigation
  // does not pin the old arrangement.
  const KEY='bajutsu-tiles-v2';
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
    const V={spec,view,panel,keys,optional,id:spec.id.replace('view-',''),dvc:0,tree:(saved[spec.id]&&valid(saved[spec.id],keys,optional))?saved[spec.id]:structuredClone(spec.def)};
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
// Apply the tier now and again whenever the window crosses it.
function initLayout(){
  applyLayoutTier();
  NARROW_MQ.addEventListener('change',applyLayoutTier);
}

export {initLayout};
