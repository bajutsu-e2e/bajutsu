// serve.compare.mjs — the evidence library's pure logic (BE-0554): narrowing the run list by its
// filters, and aligning two runs of one scenario step by step. Deliberately imports nothing and
// touches no global, so the tests run the shipped module under node. Both functions only read
// recorded facts. The comparison never says which run is right, and a filter decides nothing.

// The step phases in the order the report lists them, under the names its `data-step` uses.
const PHASES=[['setup','before_outcomes'],['main','steps'],['cleanup','after_outcomes']];

// The run directory a share URL names for one scenario, as the report's `data-scenario` writes it:
// the artifact path up to the scenario's `sid`. A run that `runsOn` conditions formed shares one
// `sid` across runs, so a bare one names nothing there.
function scenarioDir(s){
  const sid=s&&s.sid;
  if(!sid)return null;
  const nested=!!(s.engine||s.coordinates);
  const names=[...(s.artifacts||[])];
  for(const [,key] of PHASES)for(const st of s[key]||[])names.push(...(st.artifacts||[]));
  for(const a of names){
    const parts=String(a&&a.name||'').split('/');
    const i=parts.slice(0,-1).indexOf(sid);
    if(i<0)continue;
    const dir=parts.slice(0,i+1).join('/');
    if(dir!==sid||!nested)return dir;
  }
  if(s.engine)return s.engine+'/'+sid;
  return s.coordinates?null:sid;
}

function steps(s){
  const out=[];
  for(const [phase,key] of PHASES)for(const st of s[key]||[])out.push({
    step:phase+'-'+st.index, action:String(st.action||''), ok:st.ok!==false,
    duration:Number(st.duration_s)||0, reason:String(st.reason||''),
  });
  return out;
}

function fingerprint(m){
  const h=m&&m.provenance&&m.provenance.scenarioHash;
  return typeof h==='string'&&h?h:null;
}

// The scenario `name` picks out of one manifest: its directory or its name, or the only one there.
function pickScenario(m,name){
  const all=Array.isArray(m&&m.scenarios)?m.scenarios:[];
  if(!name)return all.length===1?all[0]:null;
  return all.find(s=>scenarioDir(s)===name||s.scenario===name)||null;
}

// Align two parsed manifests' steps of one scenario by position. The runs compare only when both
// carry the same scenario content fingerprint, so a differing row is never an edited scenario.
// Returns {error} or {scenario, rows, firstDiff}; each row holds the step id, each run's step (null
// past its last one), the duration difference b − a in seconds, and whether the outcomes differ.
function compareRuns(a,b,name){
  const fa=fingerprint(a);
  if(!fa||fa!==fingerprint(b))return {error:'These runs did not execute the same scenario content, so their steps do not line up.'};
  const sa=pickScenario(a,name),sb=pickScenario(b,name);
  if(!sa||!sb)return {error:'Choose a scenario both runs executed.'};
  const xa=steps(sa),xb=steps(sb),rows=[];
  for(let i=0;i<Math.max(xa.length,xb.length);i++){
    const ra=xa[i]||null,rb=xb[i]||null;
    rows.push({
      step:(ra||rb).step, a:ra, b:rb,
      delta:ra&&rb?Math.round((rb.duration-ra.duration)*1000)/1000:null,
      differs:!ra||!rb||ra.ok!==rb.ok,
    });
  }
  const first=rows.find(r=>r.differs);
  return {scenario:scenarioDir(sa)||sa.scenario, rows, firstDiff:first?first.step:null};
}

// Every scenario the two runs both executed, by the name `compareRuns` accepts.
function sharedScenarios(a,b){
  const names=m=>(Array.isArray(m&&m.scenarios)?m.scenarios:[]).map(s=>scenarioDir(s)||s.scenario);
  const inB=new Set(names(b));
  return names(a).filter(n=>inB.has(n));
}

// A run id is its start time in UTC, `YYYYMMDD-HHMMSS`; anything else has no time to filter on.
function runTime(id){
  const m=/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/.exec(String(id||''));
  return m?Date.UTC(+m[1],+m[2]-1,+m[3],+m[4],+m[5],+m[6]):null;
}
const SINCE={'24h':864e5,'7d':6048e5,'30d':2592e6};

// The runs a filter keeps. `f` holds q (free text), verdict ('pass' | 'fail' | 'cancelled' | ''), evidence (kinds
// that must all be present), platform ('' for any), since (a key of SINCE, or ''), and ids (a set a
// deep link names, or null). `now` is passed in so the result never depends on when it runs.
function filterRuns(runs,f,now){
  const q=String(f.q||'').trim().toLowerCase();
  const cutoff=SINCE[f.since]?now-SINCE[f.since]:null;
  return runs.filter(r=>{
    if(f.ids&&!f.ids.has(r.id))return false;
    if(f.verdict==='pass'&&!r.ok)return false;
    if(f.verdict==='fail'&&(r.ok||r.cancelled))return false;
    if(f.verdict==='cancelled'&&!r.cancelled)return false;
    if(f.platform&&r.platform!==f.platform)return false;
    if(f.trust==='bound'){if(!(r.ciAttestation&&r.ciAttestation.bound))return false;}
    else if(f.trust&&((r.executor&&r.executor.trust)||'unknown')!==f.trust)return false;
    const have=new Set(r.evidence||[]);
    if((f.evidence||[]).some(k=>!have.has(k)))return false;
    if(cutoff!==null){const t=runTime(r.id);if(t===null||t<cutoff)return false;}
    if(q){
      const fs=r.failingStep||{};
      const hay=[r.id,r.label,r.target,r.platform,(r.executor||{}).label,...(r.scenarios||[]),fs.action,fs.reason].join('\n').toLowerCase();
      if(!hay.includes(q))return false;
    }
    return true;
  });
}

// The collections whose slug or title holds the search text (BE-0575); an empty search keeps all.
function filterCollections(list,q){
  const needle=String(q||'').trim().toLowerCase();
  if(!needle)return list;
  return list.filter(c=>`${c.slug}\n${c.title||''}`.toLowerCase().includes(needle));
}
// The Trash confirmation's extra line when the runs being moved sit in collections, or ''. The move
// still proceeds, so this only names them (BE-0574).
function heldNote(slugs){
  return slugs.length?`\n\nAlso in ${slugs.length===1?'collection':'collections'} ${slugs.join(', ')}, where the evidence will show as missing.`:'';
}

// Whether a purge of this listing entry is refused (BE-0594): its own hold, or a protected collection.
const isHeld=e=>!!(e&&(e.hold||(e.protectedBy||[]).length));
// One line per hold on an entry, naming who keeps it and why; none for an unheld one.
function holdLines(e){
  if(!isHeld(e))return [];
  const by=h=>h.by?` (by ${h.by})`:'';
  return [...(e.hold?[`Held: ${e.hold.reason||'no reason recorded'}${by(e.hold)}`]:[]),
    ...(e.protectedBy||[]).map(p=>`Protected by collection ${p.slug}: ${p.reason||'no reason recorded'}${by(p)}`)];
}
// The delete confirmation's extra line when some of the runs being moved are held, or ''.
function holdNote(held,total){
  if(!held)return '';
  const which=total===1?'This run is held':`${held} of them ${held===1?'is':'are'} held`;
  return `\n\n${which}, so ${held===1?'it stays':'they stay'} in the Trash until released.`;
}

export {isHeld, holdLines, holdNote, compareRuns, filterRuns, filterCollections, heldNote, runTime, scenarioDir, sharedScenarios};
