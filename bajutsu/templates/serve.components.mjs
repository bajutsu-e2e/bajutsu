// serve.components.mjs — the component catalog of the serve design system (BE-0553).
// A serve.*.mjs section module (BE-0247). Each catalog entry is plain data plus a pure render
// function: `render(state)` returns an HTML string styled by the `.bj-*` rules in serve.css, which
// read only the design tokens (serve.themes.css). That is the whole component method: no build
// step, no shadow DOM (so serve.css and the tiling layout reach every part), and the same
// template-string style the other modules already use. Hover and focus are drawn by pairing each
// pseudo-class rule with a forced `.is-hover` / `.is-focus` class, so the reference page can show
// every state at once without a real pointer.
import {esc} from './serve.core.mjs';

// State name → the modifier class the CSS pairs with the matching pseudo-class or attribute.
const MOD={hover:' is-hover',focus:' is-focus',inactive:' is-inactive',error:' is-error',selected:' is-selected',active:' is-active',checked:' is-checked',pass:' is-pass',fail:' is-fail',running:' is-running',info:' is-info',warning:' is-warning',ok:' is-ok',danger:' is-danger',set:' is-set'};
const m=s=>MOD[s]||'';
const dis=s=>s==='inactive'?' disabled aria-disabled="true"':'';
const btn=(kind,label)=>s=>`<button type="button" class="bj-btn bj-btn-${kind}${m(s)}"${dis(s)}>${esc(label)}</button>`;
const field=(tag,inner)=>s=>tag==='input'
  ?`<input class="bj-input${m(s)}" type="text" value="${s==='error'?'':'checkout'}" placeholder="name"${dis(s)}>`
  :`<${tag} class="bj-input${m(s)}"${dis(s)}>${inner}</${tag}>`;

const BASIC=['normal','hover','focus','inactive'];
const FIELD=['normal','hover','focus','inactive','error'];

// id, group, label, tokens it reads, states it draws, render(state).
const CATALOG=[
  {id:'button-primary',group:'Actions',label:'Button, primary',tokens:['--acc','--on-acc','--radius-md','--fs-sm'],states:BASIC,render:btn('primary','Run')},
  {id:'button-default',group:'Actions',label:'Button, default',tokens:['--bg2','--line','--fg','--radius-md'],states:BASIC,render:btn('default','Refresh')},
  {id:'button-danger',group:'Actions',label:'Button, danger',tokens:['--ng','--on-ng','--radius-md'],states:BASIC,render:btn('danger','Delete')},
  {id:'icon-button',group:'Actions',label:'Icon button',tokens:['--line','--fg','--radius-md'],states:BASIC,render:s=>`<button type="button" class="bj-iconbtn${m(s)}" aria-label="Close"${dis(s)}>×</button>`},
  {id:'link-button',group:'Actions',label:'Link button',tokens:['--acc','--fs-sm'],states:BASIC,render:s=>`<button type="button" class="bj-link${m(s)}"${dis(s)}>Open report</button>`},

  {id:'status-pill',group:'Status',label:'Pass and fail pill',tokens:['--ok','--on-ok','--ng','--on-ng','--run','--on-run','--radius-lg'],states:['pass','fail','running'],render:s=>`<span class="bj-pill${m(s)}">${esc(s==='pass'?'pass':s==='fail'?'fail':'running')}</span>`},
  {id:'severity-stripe',group:'Status',label:'Severity stripe',tokens:['--info','--warn','--ng','--card','--line'],states:['info','warning','error'],render:s=>`<div class="bj-stripe${m(s)}"><span>${esc(s==='error'?'Selector matched nothing':s==='warning'?'Slow step':'Step recorded')}</span></div>`},
  {id:'evidence-badge',group:'Status',label:'Evidence badge',tokens:['--mut','--on-mut','--ng','--on-ng','--radius-sm'],states:['video','network','log','crash'],render:s=>`<span class="bj-badge${s==='crash'?' is-fail':''}">${esc(s)}</span>`},

  {id:'top-nav',group:'Navigation',label:'Top navigation',tokens:['--mut','--fg','--acc','--line'],states:['normal','hover','active','focus','inactive'],render:s=>`<button type="button" class="bj-navitem${m(s)}"${dis(s)}>Replay</button>`},
  {id:'tabs',group:'Navigation',label:'Tabs',tokens:['--mut','--fg','--acc'],states:['normal','hover','active','focus'],render:s=>`<button type="button" class="bj-tab${m(s)}">Summary</button>`},
  {id:'filter-chip',group:'Navigation',label:'Filter chip',tokens:['--line','--fg','--acc','--on-acc','--radius-lg'],states:['normal','hover','selected','focus'],render:s=>`<button type="button" class="bj-chip${m(s)}">failed</button>`},
  {id:'breadcrumb',group:'Navigation',label:'Breadcrumb',tokens:['--mut','--acc','--fs-sm'],states:['normal','hover','focus'],render:s=>`<nav class="bj-crumbs" aria-label="Breadcrumb"><a href="#" class="bj-crumb${m(s)}">Runs</a><span>/</span><a href="#" class="bj-crumb">checkout</a><span>/</span><span aria-current="page">step 4</span></nav>`},

  {id:'table',group:'Data',label:'Table',tokens:['--line','--mut','--bg2','--fs-sm','--sp-3'],states:['normal','hover'],render:s=>`<table class="bj-table"><thead><tr><th>Scenario</th><th>Result</th></tr></thead><tbody><tr class="${s==='hover'?'is-hover':''}"><td>login</td><td>pass</td></tr><tr><td>checkout</td><td>fail</td></tr></tbody></table>`},
  {id:'list-row',group:'Data',label:'List row with a thumbnail',tokens:['--card','--line','--bg2','--acc','--radius-md'],states:['normal','hover','selected','focus'],render:s=>`<div class="bj-listrow${m(s)}" tabindex="0"><span class="bj-thumb"></span><span><b>checkout</b><br><span class="muted">3 steps · 12s</span></span></div>`},
  {id:'key-value',group:'Data',label:'Key-value list',tokens:['--mut','--fg','--fs-sm','--sp-2'],states:['normal'],render:()=>`<dl class="bj-kv"><dt>device</dt><dd>iPhone 17</dd><dt>duration</dt><dd>12.4s</dd></dl>`},
  {id:'timeline-bar',group:'Data',label:'Timeline bar',tokens:['--ok','--ng','--bg2','--radius-sm'],states:['normal','error'],render:s=>`<div class="bj-timeline"><span style="width:40%;background:var(--ok)"></span><span style="width:25%;background:var(--ok)"></span><span style="width:20%;background:var(${s==='error'?'--ng':'--ok'})"></span></div>`},
  {id:'empty-state',group:'Data',label:'Empty state',tokens:['--mut','--line','--fs-sm','--sp-5'],states:['normal'],render:()=>`<div class="bj-empty"><b>No runs yet</b><span>Run a scenario and its evidence appears here.</span></div>`},

  {id:'text-field',group:'Input',label:'Text field',tokens:['--bg2','--line','--fg','--acc','--ng','--radius-md'],states:FIELD,render:field('input')},
  {id:'select',group:'Input',label:'Select',tokens:['--bg2','--line','--fg','--acc','--ng','--radius-md'],states:FIELD,render:field('select','<option>iPhone 17</option><option>Pixel 9</option>')},
  {id:'checkbox',group:'Input',label:'Checkbox',tokens:['--acc','--line','--fg'],states:['normal','checked','focus','inactive'],render:s=>`<label class="bj-check${m(s)}"><input type="checkbox"${s==='checked'?' checked':''}${dis(s)}> Retry on failure</label>`},
  {id:'file-drop',group:'Input',label:'File drop zone',tokens:['--line','--acc','--mut','--radius-lg'],states:['normal','hover','inactive'],render:s=>`<div class="bj-drop${m(s)}">Drop a scenario file here</div>`},
  {id:'secret-field',group:'Input',label:'Write-once secret field',tokens:['--bg2','--line','--ok','--mut','--radius-md'],states:['normal','set','focus','inactive'],render:s=>`<span class="bj-secret${m(s)}"><input class="bj-input" type="password" placeholder="${s==='set'?'••••••••':'not set'}"${dis(s)}><span class="bj-secret-state">${s==='set'?'stored':'write-once'}</span></span>`},

  {id:'pane',group:'Layout',label:'Pane',tokens:['--card','--line','--acc','--radius-lg','--sp-4'],states:['normal','focus'],render:s=>`<div class="bj-pane${m(s)}" tabindex="0"><div class="bj-pane-head">Log</div><div class="bj-pane-body">12 lines</div></div>`},
  {id:'divider',group:'Layout',label:'Divider',tokens:['--line','--acc'],states:['normal','hover'],render:s=>`<div class="bj-divider${m(s)}" role="separator"></div>`},
  {id:'tile-grip',group:'Layout',label:'Tile grip',tokens:['--mut','--acc','--line','--radius-sm'],states:['normal','hover'],render:s=>`<span class="bj-grip${m(s)}" aria-label="Move pane">⠿</span>`},

  {id:'modal',group:'Overlay',label:'Modal',tokens:['--scrim','--card','--line','--radius-lg','--sp-5'],states:['normal'],render:()=>`<div class="bj-scrim"><div class="bj-modal"><div class="bj-modal-head">Open config</div><p>Pick a config file to bind.</p></div></div>`},
  {id:'toast',group:'Overlay',label:'Toast',tokens:['--card','--line','--ok','--ng','--info','--radius-md'],states:['info','ok','error'],render:s=>`<div class="bj-toast${m(s)}" role="status">${esc(s==='error'?'Run failed to start':s==='ok'?'Scenario saved':'Report copied')}</div>`},
  {id:'confirm-dialog',group:'Overlay',label:'Confirmation dialog',tokens:['--scrim','--card','--ng','--on-ng','--radius-lg'],states:['normal','danger'],render:s=>`<div class="bj-scrim"><div class="bj-modal"><div class="bj-modal-head">${s==='danger'?'Delete this run?':'Discard changes?'}</div><div class="bj-modal-actions"><button type="button" class="bj-btn bj-btn-default">Cancel</button><button type="button" class="bj-btn bj-btn-${s==='danger'?'danger':'primary'}">${s==='danger'?'Delete':'Discard'}</button></div></div></div>`},
];

const GROUPS=['Actions','Status','Navigation','Data','Input','Layout','Overlay'];

export {CATALOG,GROUPS};
