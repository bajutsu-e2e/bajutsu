// serve.layout.mjs — renders the declarative layout file (serve.layout.yaml) into the page's screens.
// A serve.*.mjs section module (BE-0247). The server validates the file and embeds it as JSON in
// <script id="layout-data">; this module turns each screen into HTML, binds handlers by name, and
// puts the result where the template left a `data-layout-screen` placeholder. It imports nothing,
// so it evaluates before every other section and the screens exist by the time they query the DOM.
// The render functions are pure (data in, HTML string out), so a Node.js test renders a screen
// without a browser. The file holds names, never code: `when` names a predicate, `on` names an action.
import {renderSection, renderGroup} from './serve.components.mjs';

const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

// Named list icons: the inner markup of a 16×16 line icon, so the file names an icon instead of carrying SVG.
const ICONS={
  file:'<path d="M3.5 1.5h6l3 3v10h-9z"/><path d="M9.5 1.5v3h3M5.5 8h5M5.5 11h5"/>',
  sparkle:'<path d="M8 1.5l1.4 3.6 3.6 1.4-3.6 1.4L8 11.5 6.6 7.9 3 6.5l3.6-1.4zM12.5 10.5l.6 1.4 1.4.6-1.4.6-.6 1.4-.6-1.4-1.4-.6 1.4-.6z"/>',
  lock:'<rect x="3" y="7" width="10" height="7" rx="1.5"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/>',
  bug:'<path d="M5.5 5.5a2.5 2.5 0 0 1 5 0M4 7.5h8v2a4 4 0 0 1-8 0zM8 7.5v6M2 7.5h2M12 7.5h2M2.5 11.5h2M11.5 11.5h2M3 4l1.5 1.5M13 4l-1.5 1.5"/>',
  server:'<rect x="2" y="2.5" width="12" height="4.5" rx="1"/><rect x="2" y="9" width="12" height="4.5" rx="1"/><path d="M4.5 4.75h.01M4.5 11.25h.01"/>',
  palette:'<path d="M8 1.5a6.5 6.5 0 1 0 0 13c1 0 1.5-.7 1.5-1.5 0-1.5 1-1.5 2-1.5 1.7 0 3-1 3-2.7A7.3 7.3 0 0 0 8 1.5z"/><path d="M5 7.5h.01M8 5h.01M11 7h.01"/>',
  people:'<circle cx="5.5" cy="5.5" r="2"/><circle cx="11" cy="6.5" r="1.7"/><path d="M1.5 13c0-2.3 1.8-4 4-4s4 1.7 4 4M10 9.4c2.2-.3 4.5.9 4.5 3.6"/>',
  bars:'<path d="M2.5 13.5h11M4.5 13.5V8M8 13.5V3.5M11.5 13.5V6"/>',
  pulse:'<path d="M1.5 8h2.5l1.5-4.5 3 9 1.5-4.5h4"/>',
  target:'<circle cx="8" cy="8" r="5.5"/><circle cx="8" cy="8" r="2.5"/>',
  compare:'<path d="M3 3v10M13 3v10M3 8h10M5.5 5.5L3 8l2.5 2.5M10.5 5.5L13 8l-2.5 2.5"/>',
  pie:'<path d="M8 2.5a5.5 5.5 0 1 0 5.5 5.5H8z"/><path d="M9.5 1.5A5 5 0 0 1 14.5 6.5H9.5z"/>',
};

// Predicates decide whether a node shows when the screen is first drawn. A flag still false at that point
// (the config has not answered yet) keeps the node hidden, and the module that learns the answer reveals it.
const PREDICATES={
  'always':()=>true,
  'orgs-listed':ctx=>!!ctx.flags.orgsListed,
  'multi-target':ctx=>!!ctx.flags.multiTarget,
};

// Actions are the handlers a node's `on` map names. A module registers one with registerAction(name, fn);
// fn(node, element, ctx) runs on a delegated event. The file never holds the function itself.
const ACTIONS=new Map();
function registerAction(name,fn){ACTIONS.set(name,fn)}

const attrs=o=>Object.entries(o||{}).map(([k,v])=>` ${esc(k)}="${esc(v)}"`).join('');
const common=(n,extra='')=>`${n.dom_id?` id="${esc(n.dom_id)}"`:''}${n.testid?` data-testid="${esc(n.testid)}"`:''}${extra}`;
const hide=(n,ctx)=>(n.when&&!PREDICATES[n.when](ctx))||(n.props&&n.props.hidden)?' hidden':'';
// Event names a node binds, as a data attribute the delegated listener reads.
const bound=n=>n.on?` data-on="${esc(Object.entries(n.on).map(([e,a])=>`${e}:${a}`).join(' '))}"`:'';

// Leaf components. Each takes (node, props) and returns markup; the classes are the design system's.
const COMPONENTS={
  hint:(n,p)=>`<div class="${esc(p.class||'fshint')}"${common(n,hide(n,CTX)+bound(n))}>${p.html!==undefined?p.html:esc(p.text)}</div>`,
  block:(n,p)=>{const t=esc(p.tag||'div');return `<${t}${p.class?` class="${esc(p.class)}"`:''}${common(n,attrs(p.attrs)+hide(n,CTX)+bound(n))}>${p.html||''}</${t}>`},
  checkbox:(n,p)=>`<label class="bj-check"${hide(n,CTX)}><input type="checkbox"${common(n)}${bound(n)}> ${esc(p.label)}</label>`,
  button:(n,p)=>`<button type="button" class="bj-btn bj-btn-${esc(p.kind||'default')}"${common(n,hide(n,CTX))}${bound(n)}>${esc(p.label)}</button>`,
};
let CTX={flags:{}};

// A slot's name is `legacy:<id>`: the id of the block, in the template's legacy container, that fills it.
const slot=name=>`<div data-slot="${esc(name.replace(/^legacy:/,''))}"></div>`;

function renderNode(n,ctx,nested=true){
  if(n.slot)return slot(n.slot);
  if(n.use)return COMPONENTS[n.use](n,n.props||{});
  // A group; one inside another group is `nested`.
  return renderGroup({title:n.title,dom_id:n.dom_id,testid:n.testid,hidden:!!hide(n,ctx),nested},(n.children||[]).map(c=>renderNode(c,ctx)).join(''));
}

function renderSectionBody(s,screen,ctx,selected){
  if(s.slot)return slot(s.slot);
  const body=(s.groups||[]).map(g=>renderNode(g,ctx,false)).join('');
  return renderSection({panelId:'setpanel-'+s.id,key:s.id,keyAttr:'data-section-panel',testid:s.panel_testid||`${screen.id}.panel-${s.id}`,hidden:!selected},body);
}

function renderTab(s,screen,ctx,selected){
  const t=s.testid||`${screen.id}.tab-${s.id}`;
  const hid=s.when&&!PREDICATES[s.when](ctx)?' hidden':'';
  return `<button class="bj-md-item${selected?' is-selected':''}" type="button" role="tab" aria-selected="${selected}" ${esc(screen.key_attr||'data-section')}="${esc(s.id)}" data-testid="${esc(t)}"${hid} title="${esc(s.title)}"><svg class="ico" viewBox="0 0 16 16" aria-hidden="true">${ICONS[s.icon]}</svg><span class="lbl">${esc(s.title)}</span></button>`;
}

// One screen: the list on the left, one panel per section on the right, then the screen's own tail.
function renderScreen(screen,ctx={flags:{}}){
  CTX=ctx;
  const secs=screen.sections;
  const tabs=secs.map((s,i)=>renderTab(s,screen,ctx,i===0)).join('');
  const panels=secs.map((s,i)=>renderSectionBody(s,screen,ctx,i===0)).join('');
  const tail=(screen.detail_tail||[]).map(n=>renderNode(n,ctx)).join('');
  const after=(screen.tail||[]).map(n=>renderNode(n,ctx)).join('');
  return `<main id="view-${esc(screen.id)}" class="${esc(screen.element_class||'bj-md screen')}" data-testid="view.${esc(screen.id)}" hidden>`
    +`<nav class="bj-md-list" role="tablist" aria-orientation="vertical" aria-label="${esc(screen.nav_label||screen.title)}"${attrs(screen.nav_attrs)} data-testid="${esc(screen.nav_testid||screen.id+'.tabs')}">${tabs}</nav>`
    +`<div class="bj-md-detail"><button type="button" class="bj-link bj-md-back" data-testid="${esc(screen.back_testid||screen.id+'.back-to-list')}">Back to list</button>${panels}${tail}</div>${after}</main>`;
}

// Every name a layout node uses, for the tests that compare the file with the registries.
function namesUsed(layout){
  const used={use:new Set(),when:new Set(),on:new Set(),icon:new Set()};
  const walk=n=>{
    if(n.use)used.use.add(n.use);
    if(n.when)used.when.add(n.when);
    for(const a of Object.values(n.on||{}))used.on.add(a);
    (n.children||[]).forEach(walk);
  };
  for(const sc of layout.screens){
    [...(sc.detail_tail||[]),...(sc.tail||[])].forEach(walk);
    for(const s of sc.sections){
      if(s.icon)used.icon.add(s.icon);
      if(s.when)used.when.add(s.when);
      (s.groups||[]).forEach(walk);
    }
  }
  return used;
}

// Delegated binding: one listener per event type on the document, so a handler needs neither its own
// listener nor a selector. An element opts in through data-on="event:action".
function bindActions(root,ctx){
  const events=new Set();
  root.querySelectorAll('[data-on]').forEach(el=>el.dataset.on.split(' ').forEach(p=>events.add(p.split(':')[0])));
  events.forEach(ev=>root.addEventListener(ev,e=>{
    const el=e.target.closest('[data-on]');
    if(!el)return;
    for(const p of el.dataset.on.split(' ')){
      const [name,action]=p.split(':');
      if(name===ev&&ACTIONS.has(action))ACTIONS.get(action)(el,e,ctx);
    }
  }));
}

// Replace each screen's placeholder with its rendering, then move each legacy block into its slot.
function mountLayout(doc=document){
  const data=doc.getElementById('layout-data');
  if(!data)return;
  const layout=JSON.parse(data.textContent);
  const ctx={flags:{}};
  for(const screen of layout.screens){
    const holder=doc.querySelector(`[data-layout-screen="${screen.id}"]`);
    if(!holder)continue;
    const tpl=doc.createElement('template');
    tpl.innerHTML=renderScreen(screen,ctx);
    tpl.content.querySelectorAll('[data-slot]').forEach(ph=>{
      const legacy=doc.getElementById(ph.dataset.slot);
      if(legacy)ph.replaceWith(legacy);else ph.remove();
    });
    holder.replaceWith(tpl.content);
  }
  bindActions(doc,ctx);
}

if(typeof document!=='undefined')mountLayout();

export {ICONS,PREDICATES,ACTIONS,COMPONENTS,registerAction,bindActions,renderScreen,namesUsed,mountLayout};
