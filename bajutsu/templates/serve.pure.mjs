// serve.pure.mjs — the pure layer of the serve Web UI (BE-0560 unit 4, rule 8 of BE-0560).
// Imports nothing, touches no DOM, no fetch, and no globals, so node can import it (and the
// components above it) with no shim. Everything here is a plain data-in / data-out helper that
// used to live in serve.core.mjs among the fetch and state code.

// The failure value a caller passes as its `fallback` when it must tell "the request failed" apart
// from "the result was legitimately empty" (#1716). Frozen and compared by identity, so no server
// payload can ever be mistaken for one.
const FETCH_ERROR=Object.freeze({fetchError:true});
function isFetchError(v){return v===FETCH_ERROR}
// The failure value for `fallback`. An `{error:'…'}` fallback marks a call site that renders
// `d.error`, so a failing response carrying its own message hands that message through — the server's
// specific reason beats a generic stand-in. Every other shape (an empty list, null, FETCH_ERROR)
// passes straight back, so an error body can never reach a caller as data.
function failedJSON(fallback,body){
  return fallback&&typeof fallback.error==='string'&&body&&typeof body.error==='string'&&body.error
    ?{...fallback,error:body.error}
    :fallback;
}

// What a write resolves to. A non-2xx or an unreadable body always carries an `error`, the server's
// own message when it sent one, so a caller tells success from failure by that one key.
function writeResult(ok,status,body,failure){
  const data=body!==null&&typeof body==='object'?body:null;
  if(ok&&data)return data;
  const error=data&&typeof data.error==='string'&&data.error?data.error:failure+' (HTTP '+status+')';
  return {...data,error};
}

// report.js repeats this line, as a classic script that can import nothing; a test keeps them equal.
function esc(s){return (s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}

const GRADE_CLASS={Stable:'stable',Moderate:'moderate',Fragile:'fragile'};
const GRADE_RANK={Stable:0,Moderate:1,Fragile:2};
function gradeSummary(reports){
  const grade=reports.reduce((w,r)=>GRADE_RANK[r.grade]>GRADE_RANK[w]?r.grade:w,'Stable');
  const sel=reports.reduce((a,r)=>a+r.selectors,0);
  const stable=reports.reduce((a,r)=>a+r.stable,0);
  return {grade,text:grade+(sel?' · '+stable+'/'+sel+' id-based':'')};
}

const DR_GRADE_CLASS={Ready:'ready',Partial:'partial',Blocked:'blocked'};
// The score's "what to fix" list: unnamed controls, off-namespace ids, and duplicate ids.
function doctorFindings(score){
  const out=[];
  if(score.noActionable)out.push('no actionable elements — is the app on the expected screen and loaded?');
  (score.missingId||[]).forEach(m=>out.push('missing id: '+(m.label||'(no label)')+' ['+(m.traits||[]).join(', ')+']'));
  (score.offNamespace||[]).forEach(i=>out.push('off-namespace id: '+i));
  (score.duplicates||[]).forEach(i=>out.push('duplicate id: '+i));
  return out;
}

function cfgIsContainer(v){return v!==null&&typeof v==='object'}
function cfgScalar(v){return v===null?'null':(typeof v==='string'?v:String(v))}
function cfgScalarClass(v){return v===null?'nul':(typeof v==='boolean'?'bool':(typeof v==='number'?'num':'str'))}

// A worker's routing tokens, sorted into what the Workers page draws (BE-0558). `cap:<route>:<name>`
// and `setting:<route>:<name>` form a name-by-route matrix; every other token lists under the text
// before its first colon, and one with no colon under `bare`. Maps, since a worker chooses the text.
function parseCapabilities(tokens){
  const axes=new Map(),bare=[],matrices={cap:new Map(),setting:new Map()};
  for(const token of tokens){
    const i=token.indexOf(':');
    if(i<0){bare.push(token);continue;}
    const axis=token.slice(0,i),rest=token.slice(i+1),j=rest.indexOf(':');
    if(Object.hasOwn(matrices,axis)&&j>0){
      const name=rest.slice(j+1);
      if(!matrices[axis].has(name))matrices[axis].set(name,new Set());
      matrices[axis].get(name).add(rest.slice(0,j));
    }else{
      if(!axes.has(axis))axes.set(axis,[]);
      axes.get(axis).push(rest);
    }
  }
  const table=names=>({
    routes:[...new Set([...names.values()].flatMap(routes=>[...routes]))].sort(),
    rows:[...names].map(([name,routes])=>({name,routes:[...routes].sort()})).sort((a,b)=>a.name.localeCompare(b.name,'en')),
  });
  return {axes:[...axes],bare,cap:table(matrices.cap),setting:table(matrices.setting)};
}

// The axes the detail panel names and explains. An axis missing here still shows, under "Other", so
// a new routing axis needs no change on either side.
const AXIS_SECTIONS=[
  {title: 'Runs on', axes: [
    ['platform', 'Platforms'],
    ['route', 'Routes', 'The ways this worker drives a target.'],
    ['kind', 'Device kinds'],
    ['device', 'Connected devices', 'Real devices plugged into the machine.'],
    ['', 'Device families', 'Simulator and device families it can offer.'],
    ['environment', 'Environment'],
  ]},
  {title: 'Machine', axes: [
    ['host', 'Host OS'],
    ['machine', 'Machine id'],
  ]},
  {title: 'Execution', axes: [
    ['build', 'Can build', 'Platforms whose app it can build from the target’s build setting.'],
    ['runner', 'Test runner', 'resolve: it finds the XCUITest runner for a real iOS device itself.'],
    ['job', 'Job types'],
    ['command-execution', 'Shell commands from', 'Config sources whose command lines it may run.'],
    ['named-execution', 'Named commands from', 'Config sources that may call its named commands.'],
    ['named-command', 'Named commands'],
    ['cap', 'Routing flags'],
  ]},
];

// The matrix rows under their headings: names sharing a prefix before a dot (`deviceControl.push`)
// sit under that prefix, and the rest come first under no heading.
function capabilityRows(rows){
  const groups=new Map([['',[]]]);
  for(const {name,routes} of rows){
    const dot=name.indexOf('.');
    const head=dot<0?'':name.slice(0,dot);
    if(!groups.has(head))groups.set(head,[]);
    groups.get(head).push({label:dot<0?name:name.slice(dot+1),routes});
  }
  return [...groups].filter(([,members])=>members.length).map(([head,members])=>({head,members}));
}

// Which parsed axes each named section shows, and which are left over for "Other". The `''` entry
// claims the tokens that carry no colon.
function sectionAxes({axes,bare}){
  const axis=new Map(axes);
  if(bare.length)axis.set('',bare);
  const known=new Set(),sections=[];
  for(const {title,axes:named} of AXIS_SECTIONS){
    const entries=named.filter(([key])=>axis.has(key)).map(([key,label,note])=>{known.add(key);return [label,axis.get(key),note];});
    if(entries.length)sections.push({title,entries});
  }
  return {sections,other:[...axis].filter(([key])=>!known.has(key))};
}

// What the triage panel may do with a proposed fix: `apply` offers the write, `refused` shows the
// diff with the laxer-guard warnings and no write control, `missing` is a fix whose fragment is no
// longer in the source, `none` is no fix at all. A flagged fix is never offered, as `triage --apply
// --write` never writes one (BE-0023). A payload with no `laxer` list cannot vouch for its fix, so
// it is refused too rather than passed off as safe.
const TRIAGE_UNGUARDED='the triage result carries no laxer-guard analysis, so the fix cannot be checked';
function triageFixState(d){
  if(!d.fix)return {kind:'none',warnings:[]};
  if(!(d.apply&&d.apply.count>0))return {kind:'missing',warnings:[]};
  const warnings=Array.isArray(d.laxer)?d.laxer.map(String):[TRIAGE_UNGUARDED];
  return {kind:warnings.length?'refused':'apply',warnings};
}

// Guards against a slow earlier response overwriting what a newer request drew. Each `latest()` call
// takes the next turn and returns a check that stays true until another one is taken.
function latest(){
  let taken=0;
  return ()=>{const mine=++taken;return ()=>taken===mine};
}
// The same guard for a read that repeats on a timer or on every log line, where keeping only the
// newest request would draw nothing while answers lag behind. Each call takes a ticket; the ticket's
// claim succeeds unless a later one has already claimed.
function sequence(){
  let taken=0,shown=0;
  return ()=>{const mine=++taken;return ()=>{if(mine<shown)return false;shown=mine;return true}};
}

// The log line for why a finished job failed, or '' when its result names no reason.
function jobErrorLine(j){return j&&j.error&&!j.cancelled?'error: '+j.error:''}

// ---- embedding a report in a shadow root ----
// A report's relative asset URLs resolve against its run directory: a shadow root has no <base>.
function resolveAssetURLs(html,base){
  return html.replace(/\b(src|href|poster)="(?!https?:|data:|\/|#)([^"]*)"/g,(_,attr,path)=>`${attr}="${base}${path}"`);
}
// The report's dark accents sit in one OS media query; an embed that follows the Web UI's appearance
// swaps it for `media`.
function followAppearance(css,media){return css.replace(/@media \(prefers-color-scheme: dark\)/g,'@media '+media)}
// A report.html stored before its CSS named :host styles only :root and body, which match nothing in
// a shadow root. Current CSS needs no rewrite and passes through.
function legacyShadowCSS(css,embed){
  if(/:host[\s,({]/.test(css))return css;
  const own=embed?css.replace(/:root\{--[^}]*\}/g,''):css;  // an embed takes the Web UI's palette
  return own.replace(/:root/g,':host').replace(/(^|[\s,>}])body([\s{])/g,'$1:host$2');
}

export {resolveAssetURLs, followAppearance, legacyShadowCSS, writeResult, latest, sequence, jobErrorLine, triageFixState, capabilityRows, sectionAxes, parseCapabilities, esc, FETCH_ERROR, isFetchError, failedJSON, GRADE_CLASS, GRADE_RANK, gradeSummary, DR_GRADE_CLASS, doctorFindings, cfgIsContainer, cfgScalar, cfgScalarClass};

// A run's verdict in the lists that show one. A run that is red only because it was cancelled reads
// as neither passed nor failed.
export function runVerdict(r){return r.ok?'passed':r.cancelled?'cancelled':'failed';}
export function runDot(r){return {passed:'ok',cancelled:'cancel',failed:'ng'}[runVerdict(r)];}
export function runCancelNote(r){return runVerdict(r)==='cancelled'?' · cancelled':'';}
