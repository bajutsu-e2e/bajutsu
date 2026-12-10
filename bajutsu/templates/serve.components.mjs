// serve.components.mjs — the component catalog of the serve design system (BE-0553).
// A serve.*.mjs section module (BE-0247). Each catalog entry is plain data plus a pure render
// function: `render(state)` returns an HTML string styled by the `.bj-*` rules in serve.components.css, which
// take every color, type size, space, and radius from a design token (serve.tokens.css). That is the whole component method: no build
// step, no shadow DOM (so the CSS layers and the tiling layout reach every part), and the same
// template-string style the other modules already use. Hover and focus are drawn by pairing each
// pseudo-class rule with a forced `.is-hover` / `.is-focus` class, so the reference page can show
// every state at once without a real pointer.
import {esc} from './serve.pure.mjs';

// State name → the modifier class the CSS pairs with the matching pseudo-class or attribute.
const MOD={hover:' is-hover',focus:' is-focus',inactive:' is-inactive',error:' is-error',selected:' is-selected',active:' is-active',checked:' is-checked',pass:' is-pass',fail:' is-fail',running:' is-running',info:' is-info',warning:' is-warning',ok:' is-ok',danger:' is-danger',set:' is-set'};
const m=s=>MOD[s]||'';
const dis=s=>s==='inactive'?' disabled aria-disabled="true"':'';
// A screen that needs real content passes a second, data argument (BE-0560 unit 2): label text,
// the action/testid/id/title identity attributes, an extra per-view class, a disabled flag, and
// an idle label (`data-idle`, the text a busy button returns to — setBusy reads it).
// Every interpolated value is escaped here, at the boundary (rule 5). With no data argument each
// render below returns exactly the sample markup the Design tab has always drawn. The one
// exception is the table's `head`/`rows`: those are cell markup the caller renders first (with
// its own esc on every value), because a cell can hold a button or a sparkline, not just text.
const dattrs=d=>`${d.action?` data-action="${esc(d.action)}"`:''}${d.act?` data-act="${esc(d.act)}"`:''}${d.testid?` data-testid="${esc(d.testid)}"`:''}${d.id?` id="${esc(d.id)}"`:''}${d.title?` title="${esc(d.title)}"`:''}${d.idle?` data-idle="${esc(d.idle)}"`:''}`;
const dcls=d=>d.cls?` ${esc(d.cls)}`:'';
const btn=(kind,label)=>(s,d)=>d
  ?`<button type="button" class="bj-btn bj-btn-${kind}${m(s)}${dcls(d)}"${dattrs(d)}${d.disabled?' disabled':dis(s)}>${esc(d.label??label)}</button>`
  :`<button type="button" class="bj-btn bj-btn-${kind}${m(s)}"${dis(s)}>${esc(label)}</button>`;
const field=(tag,inner)=>(s,d)=>tag==='input'
  ?(d?`<input class="bj-input${m(s)}${dcls(d)}" type="text"${dattrs(d)} value="${esc(d.value??'')}" placeholder="${esc(d.placeholder??'')}"${d.disabled?' disabled':dis(s)}>`
    :`<input class="bj-input${m(s)}" type="text" value="${s==='error'?'':'checkout'}" placeholder="name"${dis(s)}>`)
  :(d&&tag==='select'?`<select class="bj-input${m(s)}${dcls(d)}"${dattrs(d)}${d.disabled?' disabled':dis(s)}>${d.options}</select>`
  :`<${tag} class="bj-input${m(s)}"${dis(s)}>${inner}</${tag}>`);

// The list-and-detail layout of the Settings, Admin, and Insights screens. `hidden` drops an entry the
// way a role-gated one is dropped (no gap); `narrow` draws the stacked phone layout with an entry open.
const listDetail=s=>{
  const item=(label,sel,hid)=>`<button type="button" class="bj-md-item${sel?' is-selected':''}" role="tab" aria-selected="${sel}"${hid?' hidden':''}>${esc(label)}</button>`;
  return `<div class="bj-md${s==='narrow'?' is-narrow is-detail':''}" style="min-width:16rem"><div class="bj-md-list" role="tablist" aria-orientation="vertical">${item('Config',true)}${item('AI',false)}${item('Orgs',false,s==='hidden')}${item('Secrets',false)}</div><div class="bj-md-detail"><button type="button" class="bj-link bj-md-back">Back to list</button><p>Bound config</p></div></div>`;
};

// The two widths of a detail column's content, by screen: narrow for Settings and Admin, full for
// Insights (Comparison first). A catalog cell is far narrower than the real measure, so the frame
// scales --measure-narrow down locally. The class still reads the token, and the cap shows against
// the frame's edge: narrow stops short of it, full reaches it.
const contentWidth=s=>`<div style="--measure-narrow:10rem;width:100%;min-width:16rem;border:1px dashed var(--line);border-radius:var(--radius-md);padding:var(--sp-3)"><div class="bj-content-${s==='full'?'full':'narrow'}" style="border:1px solid var(--line);border-radius:var(--radius-md);padding:var(--sp-4);color:var(--mut);font-size:var(--fs-sm)">${s==='full'?'Full: fills the column':'Narrow: capped at the measure'}</div></div>`;

const BASIC=['normal','hover','focus','inactive'];
const FIELD=['normal','hover','focus','inactive','error'];

// id, group, label, tokens its rules read, the .bj-* classes those rules live on (a test checks the
// two against serve.components.css), states it draws, render(state).
const CATALOG=[
  {id:'button-primary',group:'Actions',label:'Button, primary',tokens:['--focus-ring','--fs-md','--sp-4','--radius-md','--line','--bg2','--fg','--card','--mut','--cta','--on-cta'],cls:['bj-btn','bj-btn-primary'],states:BASIC,render:btn('primary','Run')},
  {id:'button-default',group:'Actions',label:'Button, default',tokens:['--focus-ring','--fs-md','--sp-4','--radius-md','--line','--bg2','--fg','--card','--mut'],cls:['bj-btn','bj-btn-default'],states:BASIC,render:btn('default','Refresh')},
  {id:'button-danger',group:'Actions',label:'Button, danger',tokens:['--focus-ring','--fs-md','--sp-4','--radius-md','--line','--bg2','--fg','--card','--mut','--ng','--on-ng'],cls:['bj-btn','bj-btn-danger'],states:BASIC,render:btn('danger','Delete')},
  {id:'button-ghost',group:'Actions',label:'Button, ghost',tokens:['--focus-ring','--fs-md','--sp-4','--radius-md','--line','--bg2','--fg','--card','--mut'],cls:['bj-btn','bj-btn-ghost'],states:BASIC,render:btn('ghost','Cancel')},
  {id:'icon-button',group:'Actions',label:'Icon button',tokens:['--focus-ring','--radius-md','--line','--bg2','--mut','--card','--fg'],cls:['bj-iconbtn'],states:BASIC,render:(s,d)=>d?`<button type="button" class="bj-iconbtn${m(s)}${dcls(d)}" aria-label="${esc(d.label??'Close')}"${dattrs(d)}${d.disabled?' disabled':dis(s)}>${esc(d.content??'×')}</button>`:`<button type="button" class="bj-iconbtn${m(s)}" aria-label="Close"${dis(s)}>×</button>`},
  {id:'link-button',group:'Actions',label:'Link button',tokens:['--focus-ring','--fs-sm','--acc'],cls:['bj-link'],states:BASIC,render:(s,d)=>d?`<button type="button" class="bj-link${m(s)}${dcls(d)}"${dattrs(d)}${d.expanded!==undefined?` aria-expanded="${!!d.expanded}"`:''}${d.hidden?' hidden':''}${d.disabled?' disabled':dis(s)}>${esc(d.label??'Open report')}</button>`:`<button type="button" class="bj-link${m(s)}"${dis(s)}>Open report</button>`},

  {id:'status-pill',group:'Status',label:'Pass and fail pill',tokens:['--sp-3','--radius-lg','--fs-sm','--ok','--on-ok','--ng','--on-ng','--run','--on-run'],cls:['bj-pill'],states:['pass','fail','running'],render:(s,d)=>d?`<span class="bj-pill${m(s)}${dcls(d)}"${dattrs(d)}>${esc(d.label??s)}</span>`:`<span class="bj-pill${m(s)}">${esc(s==='pass'?'pass':s==='fail'?'fail':'running')}</span>`},
  {id:'severity-stripe',group:'Status',label:'Severity stripe',tokens:['--info','--card','--radius-sm','--sp-2','--sp-4','--fs-sm','--warn','--ng'],cls:['bj-stripe'],states:['info','warning','error'],render:s=>`<div class="bj-stripe${m(s)}"><span>${esc(s==='error'?'Selector matched nothing':s==='warning'?'Slow step':'Step recorded')}</span></div>`},
  {id:'evidence-badge',group:'Status',label:'Evidence badge',tokens:['--sp-3','--radius-sm','--fs-xs','--mut','--on-mut','--ng','--on-ng'],cls:['bj-badge'],states:['video','network','log','crash'],render:(s,d)=>d?`<span class="bj-badge${d.fail||s==='crash'?' is-fail':''}${dcls(d)}"${dattrs(d)}>${esc(d.label??s)}</span>`:`<span class="bj-badge${s==='crash'?' is-fail':''}">${esc(s)}</span>`},

  {id:'top-nav',group:'Navigation',label:'Top navigation',tokens:['--focus-ring','--mut','--sp-3','--sp-4','--fg','--acc'],cls:['bj-navitem'],states:['normal','hover','active','focus','inactive'],render:s=>`<button type="button" class="bj-navitem${m(s)}"${dis(s)}>Replay</button>`},
  {id:'tabs',group:'Navigation',label:'Tabs',tokens:['--focus-ring','--mut','--sp-3','--sp-4','--fg','--acc','--sp-2'],cls:['bj-tab'],states:['normal','hover','active','focus'],render:s=>`<button type="button" class="bj-tab${m(s)}">Summary</button>`},
  {id:'counter',group:'Navigation',label:'Tab with a counter',tokens:['--sp-1','--line','--sp-2','--radius-lg','--bg2','--fg','--fs-xs'],cls:['bj-tabs','bj-counter'],states:['normal'],render:()=>`<div class="bj-tabs"><button type="button" class="bj-tab is-active">Steps<span class="bj-counter">12</span></button><button type="button" class="bj-tab">Network<span class="bj-counter">3</span></button></div>`},
  {id:'filter-chip',group:'Navigation',label:'Filter chip',tokens:['--focus-ring','--fs-sm','--sp-1','--sp-4','--radius-lg','--line','--fg','--acc'],cls:['bj-chip'],states:['normal','hover','selected','focus'],render:s=>`<button type="button" class="bj-chip${m(s)}">failed</button>`},
  {id:'breadcrumb',group:'Navigation',label:'Breadcrumb',tokens:['--focus-ring','--sp-3','--fs-sm','--mut','--acc'],cls:['bj-crumbs','bj-crumb'],states:['normal','hover','focus'],render:s=>`<nav class="bj-crumbs" aria-label="Breadcrumb"><a href="#" class="bj-crumb${m(s)}">Runs</a><span>/</span><a href="#" class="bj-crumb">checkout</a><span>/</span><span aria-current="page">step 4</span></nav>`},

  {id:'table',group:'Data',label:'Table',tokens:['--fs-sm','--sp-2','--sp-4','--line','--mut','--bg2'],cls:['bj-table'],states:['normal','hover'],render:(s,d)=>d?`<table class="bj-table${dcls(d)}"${dattrs(d)}><thead><tr>${d.head.join('')}</tr></thead><tbody>${d.rows.join('')}</tbody></table>`:`<table class="bj-table"><thead><tr><th>Scenario</th><th>Result</th></tr></thead><tbody><tr class="${s==='hover'?'is-hover':''}"><td>login</td><td>pass</td></tr><tr><td>checkout</td><td>fail</td></tr></tbody></table>`},
  {id:'list-row',group:'Data',label:'List row with a thumbnail',tokens:['--focus-ring','--sp-4','--sp-3','--line','--radius-md','--card','--fs-sm','--bg2','--acc','--radius-sm','--canvas'],cls:['bj-listrow','bj-thumb'],states:['normal','hover','selected','focus'],render:s=>`<div class="bj-listrow${m(s)}" tabindex="0"><span class="bj-thumb"></span><span><b>checkout</b><br><span class="muted">3 steps · 12s</span></span></div>`},
  {id:'key-value',group:'Data',label:'Key-value list',tokens:['--sp-2','--sp-5','--fs-sm','--mut'],cls:['bj-kv'],states:['normal'],render:(s,d)=>d?`<dl class="bj-kv${dcls(d)}"${dattrs(d)}>${d.pairs.filter(([,v])=>v!==undefined&&v!==null&&v!=='').map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(String(v))}</dd>`).join('')}</dl>`:`<dl class="bj-kv"><dt>device</dt><dd>iPhone 17</dd><dt>duration</dt><dd>12.4s</dd></dl>`},
  {id:'timeline-bar',group:'Data',label:'Timeline bar',tokens:['--bg2','--radius-sm','--ok','--ng'],cls:['bj-timeline'],states:['normal','error'],render:s=>`<div class="bj-timeline"><span style="width:40%;background:var(--ok)"></span><span style="width:25%;background:var(--ok)"></span><span style="width:20%;background:var(${s==='error'?'--ng':'--ok'})"></span></div>`},
  {id:'empty-state',group:'Data',label:'Empty state',tokens:['--sp-2','--sp-5','--line','--radius-lg','--mut','--fs-sm'],cls:['bj-empty'],states:['normal'],render:(s,d)=>d?`<div class="bj-empty${dcls(d)}"${dattrs(d)}>${d.title?`<b>${esc(d.title)}</b>`:''}${d.text?`<span>${esc(d.text)}</span>`:''}</div>`:`<div class="bj-empty"><b>No runs yet</b><span>Run a scenario and its evidence appears here.</span></div>`},

  {id:'text-field',group:'Input',label:'Text field',tokens:['--focus-ring','--fs-md','--sp-3','--radius-md','--line','--bg','--fg','--mut','--acc','--ng'],cls:['bj-input'],states:FIELD,render:field('input')},
  {id:'select',group:'Input',label:'Select',tokens:['--focus-ring','--fs-md','--sp-3','--radius-md','--line','--bg','--fg','--mut','--acc','--ng'],cls:['bj-input'],states:FIELD,render:field('select','<option>iPhone 17</option><option>Pixel 9</option>')},
  {id:'checkbox',group:'Input',label:'Checkbox',tokens:['--focus-ring','--sp-3','--fs-sm'],cls:['bj-check'],states:['normal','checked','focus','inactive'],render:s=>`<label class="bj-check${m(s)}"><input type="checkbox"${s==='checked'?' checked':''}${dis(s)}> Retry on failure</label>`},
  {id:'file-drop',group:'Input',label:'File drop zone',tokens:['--sp-5','--line','--radius-lg','--mut','--fs-sm','--acc','--fg'],cls:['bj-drop'],states:['normal','hover','inactive'],render:s=>`<div class="bj-drop${m(s)}">Drop a scenario file here</div>`},
  {id:'secret-field',group:'Input',label:'Write-once secret field',tokens:['--focus-ring','--fs-md','--sp-3','--radius-md','--line','--bg','--fg','--mut','--acc','--ng','--fs-xs','--ok'],cls:['bj-secret','bj-secret-state','bj-input'],states:['normal','set','focus','inactive'],render:s=>`<span class="bj-secret${m(s)}"><input class="bj-input" type="password" placeholder="${s==='set'?'••••••••':'not set'}"${dis(s)}><span class="bj-secret-state">${s==='set'?'stored':'write-once'}</span></span>`},

  {id:'pane',group:'Layout',label:'Pane',tokens:['--focus-ring','--line','--radius-md','--card','--fs-sm','--acc','--sp-3','--sp-4','--bg2','--mut'],cls:['bj-pane','bj-pane-head','bj-pane-body'],states:['normal','focus'],render:s=>`<div class="bj-pane${m(s)}" tabindex="0"><div class="bj-pane-head">Log</div><div class="bj-pane-body">12 lines</div></div>`},
  {id:'divider',group:'Layout',label:'Divider',tokens:['--line','--radius-sm','--acc'],cls:['bj-divider'],states:['normal','hover'],render:s=>`<div class="bj-divider${m(s)}" role="separator"></div>`},
  {id:'list-detail',group:'Layout',label:'List and detail',tokens:['--sp-5','--sp-1','--sp-4','--sp-2','--sp-3','--line','--bg2','--focus-ring'],cls:['bj-md','bj-md-list','bj-md-item','bj-md-detail','bj-md-back'],states:['normal','hidden','narrow'],render:listDetail},
  {id:'content-width',group:'Layout',label:'Content width',tokens:['--measure-narrow'],cls:['bj-content-narrow','bj-content-full'],states:['narrow','full'],render:contentWidth},
  {id:'tile-grip',group:'Layout',label:'Tile grip',tokens:['--sp-3','--mut','--line','--radius-sm','--acc'],cls:['bj-grip'],states:['normal','hover'],render:s=>`<span class="bj-grip${m(s)}" aria-label="Move pane">⠿</span>`},

  {id:'modal',group:'Overlay',label:'Modal',tokens:['--scrim','--sp-5','--radius-md','--card','--line','--radius-lg','--fs-sm','--sp-3'],cls:['bj-scrim','bj-modal','bj-modal-head'],states:['normal'],render:()=>`<div class="bj-scrim"><div class="bj-modal"><div class="bj-modal-head">Open config</div><p>Pick a config file to bind.</p></div></div>`},
  {id:'toast',group:'Overlay',label:'Toast',tokens:['--card','--line','--info','--radius-md','--sp-3','--sp-5','--fs-sm','--ok','--ng'],cls:['bj-toast'],states:['info','ok','error'],render:s=>`<div class="bj-toast${m(s)}" role="status">${esc(s==='error'?'Run failed to start':s==='ok'?'Scenario saved':'Report copied')}</div>`},
  {id:'confirm-dialog',group:'Overlay',label:'Confirmation dialog',tokens:['--focus-ring','--fs-md','--sp-4','--radius-md','--line','--bg2','--fg','--card','--mut','--cta','--on-cta','--ng','--on-ng','--scrim','--sp-5','--radius-lg','--fs-sm','--sp-3'],cls:['bj-scrim','bj-modal','bj-modal-head','bj-modal-actions','bj-btn','bj-btn-default','bj-btn-primary','bj-btn-danger'],states:['normal','danger'],render:s=>`<div class="bj-scrim"><div class="bj-modal"><div class="bj-modal-head">${s==='danger'?'Delete this run?':'Discard changes?'}</div><div class="bj-modal-actions"><button type="button" class="bj-btn bj-btn-default">Cancel</button><button type="button" class="bj-btn bj-btn-${s==='danger'?'danger':'primary'}">${s==='danger'?'Delete':'Discard'}</button></div></div></div>`},
];

// Group order follows first appearance in CATALOG, so a new group cannot be left off the page.
const GROUPS=[...new Set(CATALOG.map(c=>c.group))];

// The direct-import surface (BE-0560 unit 1): a screen imports one component's entry — its
// `render(state)` and its declared `states` — instead of scanning CATALOG the way the Design tab's
// table does. COMPONENTS is built from CATALOG itself, so the two surfaces are the same entries by
// construction and cannot drift apart in the source; test_catalog_runtime.py renders every entry
// in every state through both surfaces and asserts the strings agree.
const COMPONENTS=Object.fromEntries(CATALOG.map(c=>[c.id,c]));
const component=id=>COMPONENTS[id];

export {CATALOG,GROUPS,COMPONENTS,component};
