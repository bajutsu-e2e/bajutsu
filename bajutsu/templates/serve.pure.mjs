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

export {parseCapabilities, esc, FETCH_ERROR, isFetchError, failedJSON, GRADE_CLASS, GRADE_RANK, gradeSummary, DR_GRADE_CLASS, doctorFindings, cfgIsContainer, cfgScalar, cfgScalarClass};
