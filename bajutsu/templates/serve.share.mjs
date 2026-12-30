// serve.share.mjs — the share URL (BE-0544): reading it, writing it, and carrying it across a sign-in.
// Deliberately imports nothing and touches no global, so the tests can run it under node.

// The run id goes into a request path, so it is the one value checked here. A scenario or a step is
// only ever compared with the report's own attributes, where a bad value simply matches nothing.
const RUN_ID=/^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const RETURN_KEY='bajutsu.returnQuery';
// A collection slug (BE-0574) goes into a request path too, so it is checked the way the server does.
const SLUG=/^[a-z0-9][a-z0-9-]{0,62}$/;

// The link a query string names, or null when it names no run in the Evidence tab.
function parseShareQuery(search){
  const q=new URLSearchParams(search);
  const run=q.get('run')||'';
  if(q.get('tab')!=='evidence'||!RUN_ID.test(run))return null;
  const scenario=q.get('scenario')||null;
  // A step is numbered within one scenario, so it names nothing on its own. `compare` names a second
  // run to align with `run` step by step (BE-0554), checked like a run id since it is fetched too.
  const compare=q.get('compare')||'';
  // `collection` names the group a member's address links back to (BE-0574); it opens nothing itself.
  const collection=q.get('collection')||'';
  return {run,scenario,step:scenario&&q.get('step')||null,org:q.get('org')||null,
    compare:RUN_ID.test(compare)?compare:null,collection:SLUG.test(collection)?collection:null};
}

// The collection an address names (?tab=evidence&collection=…), or null. An address that also names a
// run is a member's, which parseShareQuery reads, so the collection page opens only without one.
function parseCollectionQuery(search){
  const q=new URLSearchParams(search);
  const slug=q.get('collection')||'';
  if(q.get('tab')!=='evidence'||!SLUG.test(slug)||RUN_ID.test(q.get('run')||''))return null;
  return {slug,org:q.get('org')||null};
}
function collectionQuery({slug,org}){
  const q=new URLSearchParams({tab:'evidence',collection:slug});
  if(org)q.set('org',org);
  return '?'+q.toString();
}
function collectionUrl(origin,link){return origin+'/'+collectionQuery(link)}

// The group a run-set link (?tab=history&group=…) names, or null. Checked like a run id, since the
// id goes into the request path of the group read.
function parseGroupQuery(search){
  const q=new URLSearchParams(search);
  const group=q.get('group')||'';
  return q.get('tab')==='history'&&RUN_ID.test(group)?group:null;
}

// The Settings, Account, or Admin entry a query string names (?tab=settings&section=ai), or null when it names
// neither screen. The section is only checked for shape here: which sections exist, and which this
// role may see, is the screen's own markup, so the screen falls back to its first visible entry when
// the named one is absent or hidden.
const SCREENS=['settings','account','admin'];
const SECTION=/^[a-z][a-z-]*$/;
function parseScreenQuery(search){
  const q=new URLSearchParams(search);
  const screen=q.get('tab')||'';
  if(!SCREENS.includes(screen))return null;
  const section=q.get('section')||'';
  return {screen,section:SECTION.test(section)?section:null};
}
function screenQuery(screen,section){
  const q=new URLSearchParams({tab:screen});
  if(section)q.set('section',section);
  return '?'+q.toString();
}

// The selection a daily view names: ?tab=run&section=crawl, ?tab=insights&section=usage,
// ?tab=authoring&mode=edit, ?tab=evidence&kind=crawls, ?tab=trash. Only the shape is checked; a leaf
// the page does not offer (Comparison with one target) falls back at the call site. A share link
// (?tab=evidence&run=…) is read by parseShareQuery, which runs first, so this one never meets it.
const LEAVES={run:['replay','record','crawl'],insights:['stats','flaky','coverage','metrics','usage']};
const MODES=['capture','edit','enrich'],KINDS=['runs','crawls'];
function parseViewQuery(search){
  const q=new URLSearchParams(search);
  const tab=q.get('tab')||'';
  if(LEAVES[tab]){
    const section=q.get('section')||'';
    return {tab,view:LEAVES[tab].includes(section)?section:null,kind:null,mode:null};
  }
  if(tab==='authoring'){const m=q.get('mode')||'';return {tab,view:'authoring',kind:null,mode:MODES.includes(m)?m:null}}
  if(tab==='evidence'){const k=q.get('kind')||'';return {tab,view:'evidence',kind:KINDS.includes(k)?k:null,mode:null}}
  if(tab==='trash')return {tab,view:'trash',kind:null,mode:null};
  return null;
}
// The address a leaf view holds, or null for one with no daily address (Settings and Admin keep theirs).
const TAB_OF={replay:'run',record:'run',crawl:'run',stats:'insights',flaky:'insights',coverage:'insights',metrics:'insights',usage:'insights',authoring:'authoring',trash:'trash'};
function viewQuery(view,{mode}={}){
  const tab=TAB_OF[view];
  if(!tab)return null;
  const q=new URLSearchParams({tab});
  if(LEAVES[tab])q.set('section',view);
  if(tab==='authoring'&&mode)q.set('mode',mode);
  return '?'+q.toString();
}

function shareQuery({run,scenario,step,org,compare,collection}){
  const q=new URLSearchParams({tab:'evidence',run});
  if(scenario)q.set('scenario',scenario);
  if(scenario&&step)q.set('step',step);
  if(compare)q.set('compare',compare);
  if(collection)q.set('collection',collection);
  if(org)q.set('org',org);
  return '?'+q.toString();
}

function shareUrl(origin,spot){return origin+'/'+shareQuery(spot)}

// The OAuth round trip lands on `/`, so the query waits in the tab's storage. Only the query string
// is kept, never an address or a path, so restoring it cannot send the browser anywhere else.
// `storage` is read through a function because merely naming sessionStorage can throw when the
// browser blocks it, and a lost destination must not stop the sign-in itself.
function stashReturnQuery(storage,search){
  try{
    if(search)storage().setItem(RETURN_KEY,search);else storage().removeItem(RETURN_KEY);
  }catch{/* sign-in goes on; only the destination is lost */}
}

// The stored query to put back, or null. Read once: it is removed whether or not it applies.
function takeReturnQuery(storage,{pathname,search}){
  let stored=null;
  try{stored=storage().getItem(RETURN_KEY);storage().removeItem(RETURN_KEY)}catch(e){return null}
  return stored&&stored.startsWith('?')&&pathname==='/'&&!search?stored:null;
}

export {parseCollectionQuery, collectionQuery, collectionUrl, parseGroupQuery, parseScreenQuery, parseShareQuery, parseViewQuery, viewQuery, screenQuery, shareQuery, shareUrl, stashReturnQuery, takeReturnQuery};
