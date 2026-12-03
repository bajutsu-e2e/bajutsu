// serve.design.mjs — the Design tab: a reference page for the design-token contract (BE-0553).
// A serve.*.mjs section module (BE-0247). It reads the live contract from /api/themecontract and
// paints every token with the var() the active theme resolves, so switching the theme picker
// restyles the page and a dropped-in theme shows up in full. It needs no bound config.
import {$, getJSON, esc} from './serve.core.mjs';
import {CATALOG, GROUPS} from './serve.components.mjs';

// Status tokens shown as the pill pairs the UI uses: a fill and the text color placed on it.
const STATUS=[['ok','pass'],['ng','fail'],['run','running'],['warn','warning'],['info','info'],['mut','muted']];

function colorSwatch(token){
  return `<div class="ds-swatch" data-testid="design.token-colors" data-token="${esc(token)}"><span class="ds-chip" style="background:var(${esc(token)})"></span><code>${esc(token)}</code></div>`;
}
function typeSample(token){
  return `<div class="ds-row" data-testid="design.token-typography" data-token="${esc(token)}"><code>${esc(token)}</code><span style="font-size:var(${esc(token)})">The quick brown fox</span></div>`;
}
function spaceSample(token){
  return `<div class="ds-row" data-testid="design.token-spacing" data-token="${esc(token)}"><code>${esc(token)}</code><span class="ds-bar" style="width:var(${esc(token)})"></span></div>`;
}
function shapeSample(token){
  return `<div class="ds-row" data-testid="design.token-shape" data-token="${esc(token)}"><code>${esc(token)}</code><span class="ds-box" style="border-radius:var(${esc(token)})"></span></div>`;
}
function section(title,id,body){
  return `<section class="ds-section" data-testid="design.${id}"><h2>${esc(title)}</h2>${body}</section>`;
}
function statusPills(){
  return STATUS.map(([t,label])=>`<span class="ds-pill" data-testid="design.pill" style="background:var(--${t});color:var(--on-${t})">${esc(label)}</span>`).join('');
}

// The catalog (BE-0553): one block per component, one cell per registered theme (built-in and
// dropped-in), each cell drawing every state the component declares. A nested data-theme element
// re-resolves the tokens, so all themes show side by side with no theme switch.
function themeList(){
  const list=Array.isArray(window.__bajutsuThemes)?window.__bajutsuThemes:[];
  return list.length?list:[{id:'midnight',name:'Midnight'},{id:'daylight',name:'Daylight'}];
}
function componentBlock(item,themes){
  const cells=themes.map(t=>`<div class="ds-themecell" data-theme="${esc(t.id)}"><div class="ds-themename">${esc(t.name||t.id)}</div><div class="ds-states">${item.states.map(s=>`<figure class="ds-state" data-testid="design.component-state" data-state="${esc(s)}"><div class="ds-demo">${item.render(s)}</div><figcaption>${esc(s)}</figcaption></figure>`).join('')}</div></div>`).join('');
  return `<article class="ds-component" data-testid="design.component" data-component="${esc(item.id)}"><h3>${esc(item.label)}</h3><p class="muted">Reads <code>${item.tokens.map(esc).join('</code> <code>')}</code></p><div class="ds-themes" data-theme="midnight">${cells}</div></article>`;
}
function componentSections(){
  const themes=themeList();
  return GROUPS.map(g=>section(g,`group-${g.toLowerCase()}`,CATALOG.filter(c=>c.group===g).map(c=>componentBlock(c,themes)).join(''))).join('');
}

async function loadDesign(){
  const root=$('#design-content');
  const contract=await getJSON('/api/themecontract',{error:'unreachable'});
  if(contract.error){root.innerHTML='<p class="muted" data-testid="design.error">Couldn’t load the token contract. Switch tabs and back to retry.</p>';return;}
  const names=group=>Object.keys(contract[group]||{});
  const parts=[];
  parts.push(section('Colors','colors',`<div class="ds-grid">${names('colors').map(colorSwatch).join('')}</div>`));
  parts.push(section('Status','status',`<div class="ds-pills">${statusPills()}</div>`));
  parts.push(section('Type','typography',names('typography').map(typeSample).join('')));
  parts.push(section('Spacing','spacing',names('spacing').map(spaceSample).join('')));
  parts.push(section('Shape','shape',names('shape').map(shapeSample).join('')));
  parts.push(section('Motion','motion',`<div class="ds-grid">${names('transitions').map(t=>`<div class="ds-swatch" data-testid="design.token-motion" data-token="${esc(t)}"><code>${esc(t)}</code><span class="muted">${esc(contract.transitions[t].default||'')}</span></div>`).join('')}</div>`));
  parts.push(`<h1 class="ds-h1">Components</h1>`,componentSections());
  root.innerHTML=parts.join('');
}

export {loadDesign};
