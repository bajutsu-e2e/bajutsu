// serve.settings.mjs — the Settings and Admin content sections of the serve Web UI
// (BE-0560 unit 4): the Claude API key, the scenario secrets, the Claude Code OAuth token, the
// AI provider choice with the ant sign-in, the one Save that persists them, and the Admin
// Server info view. A section module: it imports the shared helpers from serve.core.mjs and
// registers its entry points there, so core's screen framework can open these sections
// without importing this module (no cycle).
import {$, getJSON, postJSON, openScreen, refreshAiAvailability, registerHooks} from './serve.core.mjs';
import {esc} from './serve.pure.mjs';

// ---- Claude API key: write-once — shown masked only, never revealed (BE-0136) ----
let keyState={set:false,masked:''};
function setSettingsStatus(t,c){const st=$('#setstatus');st.textContent=t;st.className='keystatus '+(c||'')}
function renderKey(){
  const cur=$('#keycur'),inp=$('#apikey');
  if(keyState.set){
    cur.innerHTML='Current key: <code>'+esc(keyState.masked)+'</code>';
    inp.placeholder='Enter a new key to replace it';
  }else{cur.textContent='No key set yet.';inp.placeholder='sk-ant-…'}
}
async function loadKey(){
  const d=await getJSON('/api/apikey',{set:false});
  keyState={set:!!d.set,masked:d.masked||''};
  renderKey();
}
async function postKey(value){
  const r=await fetch('/api/apikey',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value})});
  return r.json();
}
async function clearKey(){
  if(!keyState.set){setSettingsStatus('no key to clear','ng');return}
  setSettingsStatus('clearing…','');
  let d;try{d=await postKey('')}catch(e){d={error:'request failed'}}
  if(d.error){setSettingsStatus(d.error,'ng');return}
  $('#apikey').value='';keyState={set:false,masked:''};renderKey();
  setSettingsStatus('cleared','ok');
}
$('#keyclear').addEventListener('click',clearKey);

// ---- Scenario secrets (BE-0274): the ${secrets.X} names the bound config declares, each a
// write-once masked field — the same non-disclosure shape as the API key, looped over the declared
// list. Set/cleared through POST /api/secrets (admin); the section hides entirely when none.
function renderScnSecret(row,d){
  const cur=row.querySelector('.scnsecret-cur'),inp=row.querySelector('input');
  if(d.set){cur.innerHTML='Current: <code>'+esc(d.masked||'')+'</code>';inp.placeholder='Enter a new value to replace it'}
  else{cur.textContent='Not set yet.';inp.placeholder='value'}
}
async function postScnSecret(name,value,row,err,inp){
  err.textContent='';err.className='keystatus';
  const d=await postJSON('/api/secrets',{name,value},{error:'request failed'});
  if(d.error){err.textContent=d.error;err.className='keystatus ng';return;}
  inp.value='';renderScnSecret(row,{set:!!d.set,masked:d.masked||''});
  err.textContent=d.set?'saved':'cleared';err.className='keystatus ok';
}
// Fetch the declared list and (re)render one field per name. Called on config change and when the
// Settings modal opens, so switching to a config with a different `secrets:` refreshes the panel.
// Row markup follows the innerHTML+esc pattern of renderKey/renderGitCred. `d.name` is escaped,
// like every other masked-field render, and rides on the row as a data attribute the delegated
// listener below reads back — the buttons carry data-action names, not per-row listeners
// (BE-0560 rule 4).
async function loadScenarioSecrets(){
  const sec=$('#scnsecretsection'),host=$('#scnsecrets-list');if(!sec||!host)return;
  const list=await getJSON('/api/secrets',[]);
  const items=Array.isArray(list)?list:[];
  host.textContent='';
  // On its own Settings tab the section stays visible; an empty-state line stands in when the bound
  // config declares no secrets, so the Secrets tab teaches the feature instead of showing a blank body.
  const empty=$('#scnsecrets-empty');if(empty)empty.hidden=items.length!==0;
  for(const d of items){
    const row=document.createElement('div');row.className='scnsecret';row.dataset.secret=d.name;
    row.innerHTML='<label class="keylabel">'+esc(d.name)+'</label>'
      +'<div class="keycur scnsecret-cur"></div>'
      +'<div class="keyrow"><input type="password" class="keyinput" autocomplete="off" spellcheck="false" data-testid="settings.scnsecret-input"></div>'
      +'<div class="keyactions"><button class="cfgbtn scnsecret-save" data-action="scnsecret-save" data-testid="settings.scnsecret-save">Save</button>'
      +'<button class="keyclear scnsecret-clear" data-action="scnsecret-clear" data-testid="settings.scnsecret-clear">Clear</button>'
      +'<span class="keystatus scnsecret-err"></span></div>';
    host.appendChild(row);renderScnSecret(row,d);
  }
}
// The Secrets list's one delegated listener: Save posts the row's input value, Clear posts the
// empty value, and the row supplies the name, input, and status span for either.
{
  const host=$('#scnsecrets-list');
  if(host)host.addEventListener('click',e=>{
    const btn=e.target.closest('[data-action]');if(!btn)return;
    const row=btn.closest('.scnsecret');if(!row)return;
    const inp=row.querySelector('input'),err=row.querySelector('.scnsecret-err');
    if(btn.dataset.action==='scnsecret-save')postScnSecret(row.dataset.secret,inp.value,row,err,inp);
    else if(btn.dataset.action==='scnsecret-clear')postScnSecret(row.dataset.secret,'',row,err,inp);
  });
}

// ---- Claude Code OAuth token (BE-0215): the claude-code provider's headless credential. Same
// write-once shape as the API key — masked only, never revealed — held under CLAUDE_CODE_OAUTH_TOKEN.
let ccTokState={set:false,masked:''};
function renderCcTok(){
  const cur=$('#cctokcur'),inp=$('#cctoken');if(!cur||!inp)return;
  if(ccTokState.set){
    cur.innerHTML='Current token: <code>'+esc(ccTokState.masked)+'</code>';
    inp.placeholder='Enter a new token to replace it';
  }else{cur.textContent='No token set yet.';inp.placeholder='sk-ant-oat01-…'}
}
async function loadCcTok(){
  const d=await getJSON('/api/claudecodetoken',{set:false});
  ccTokState={set:!!d.set,masked:d.masked||''};
  renderCcTok();
}
async function postCcTok(value){
  const r=await fetch('/api/claudecodetoken',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value})});
  return r.json();
}
async function clearCcTok(){
  if(!ccTokState.set){setSettingsStatus('no token to clear','ng');return}
  setSettingsStatus('clearing…','');
  let d;try{d=await postCcTok('')}catch(e){d={error:'request failed'}}
  if(d.error){setSettingsStatus(d.error,'ng');return}
  $('#cctoken').value='';ccTokState={set:false,masked:''};renderCcTok();
  setSettingsStatus('cleared','ok');
}
$('#cctokclear').addEventListener('click',clearCcTok);

// ---- AI provider: Anthropic API (Claude API key), Amazon Bedrock (AWS creds), Anthropic CLI (ant, OAuth), or Claude Code CLI (claude, subscription) ----
// Each provider's remembered model/effort/region, keyed by provider name (BE-0183); loadProv fills
// it from /api/provider's `providers` map so a dropdown change swaps to that provider's own values
// instead of leaving the previous provider's sitting in what looks like a shared textbox.
let provState={};
// Show only the selected provider's own config block — nothing until one is explicitly picked — and
// swap the model/effort/region fields to the selected provider's remembered values (BE-0183).
function renderProv(){
  const v=$('#provider').value;
  $('#apikeysection').hidden=v!=='api-key';        // the Claude API key is the api-key provider's config
  $('#bedrockfields').hidden=v!=='bedrock';        // region + model id
  $('#antfields').hidden=v!=='ant';                // ant CLI prerequisites (OAuth sign-in button)
  $('#claudecodefields').hidden=v!=='claude-code'; // claude CLI prerequisites (subscription sign-in note)
  const s=provState[v]||{};
  if(v==='bedrock'){$('#bedrock-region').value=s.region||'';$('#bedrock-model').value=s.model||'';}
  else{$('#ai-model').value=s.model||'';}          // the non-Bedrock providers share the general model field
  $('#ai-effort').value=s.effort||'';
  if(v==='ant')refreshAntLogin();                  // reflect the CLI's current sign-in state on the button
}
// ---- ant CLI SSO sign-in (BE-0175): start `ant auth login` from the Web UI instead of a terminal.
// Local serve only (the server refuses it when hosted). The button state comes from /api/provider —
// the same reachability the record/crawl gate reads — so "Signed in ✓" and the gate never disagree.
function setAntStatus(t,c){const st=$('#ant-login-status');if(st){st.textContent=t;st.className='keystatus '+(c||'')}}
async function refreshAntLogin(){
  const btn=$('#ant-login');if(!btn)return;
  const d=await getJSON('/api/provider',{});
  // claudeGap is provider-specific only once `ant` is the active provider; before Save we can't tell
  // "signed in" apart, so the button stays actionable and the login endpoint reports a missing CLI.
  const signedIn=d.provider==='ant'&&d.claudeAvailable===true;
  btn.hidden=false;btn.disabled=signedIn;
  btn.textContent=signedIn?'Signed in ✓':'Sign in with SSO';
  setAntStatus(signedIn?'signed in':'', signedIn?'ok':'');
}
// Each click bumps the generation; a poll loop bails the moment a newer click supersedes it, so a
// stale attempt (the operator abandoned the browser flow and clicked again) can't clobber the UI or
// leave two loops running. The button stays clickable throughout — clicking while a sign-in is still
// waiting restarts it (the server terminates the stuck CLI and spawns a fresh one).
let antLoginGen=0;
async function antLogin(){
  const myGen=++antLoginGen;
  const btn=$('#ant-login');
  setAntStatus('starting sign-in…','');
  const d=await postJSON('/api/ant/login',{},{error:'request failed'});
  if(myGen!==antLoginGen)return;                    // a newer click already took over
  if(d.error){await refreshAntLogin();setAntStatus(d.error,'ng');return;}  // restore button, then show why
  if(btn)btn.textContent='Retry sign-in';           // keep it enabled so a stuck flow can be restarted
  setAntStatus('complete the sign-in in your browser…','');
  for(let i=0;i<200;i++){                            // ~5 min ceiling (matches the CLI's callback timeout)
    await new Promise(r=>setTimeout(r,1500));
    if(myGen!==antLoginGen)return;                   // superseded — stop polling, let the newer loop drive
    const s=await getJSON('/api/ant/login',{state:'error',detail:'status check failed'});
    if(s.state==='running')continue;
    if(s.state==='ok'){
      // Align the server's active provider to `ant` so the record/crawl gate reflects the new
      // credential, then re-read availability and the button (which restores its label).
      try{await fetch('/api/provider',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:'ant'})});}catch{/* the status read below shows which provider applies */}
      if($('#provider').value==='ant')setSettingsStatus('signed in — provider set to ant','ok');
      refreshAiAvailability();refreshAntLogin();
    }else{
      await refreshAntLogin();                       // restore the button, then surface why it failed
      setAntStatus(s.detail||'sign-in did not complete','ng');
    }
    return;
  }
  await refreshAntLogin();
  setAntStatus('sign-in timed out — try again','ng');
}
async function loadProv(){
  // Explicit selection: don't pre-select a provider from the server's (env-derived) default —
  // the user must consciously pick one, so the #provider placeholder stays until they do. The
  // per-provider map is cached so renderProv can pre-fill each provider's own values on pick (BE-0183).
  const d=await getJSON('/api/provider',{});
  provState=d.providers||{};
  $('#ai-language').value=d.language||'auto';  // AI output language (BE-0188); blank env = auto
  renderProv();
}
// One delegated listener: the gate banner's "Open Settings" button is re-created on every refresh.
document.addEventListener('click',e=>{if(e.target.closest('[data-open-settings]'))openSettings('ai');});

// ---- Settings: one Save persists the provider; the API key saves on every path but Bedrock ----
async function saveSettings(){
  const provider=$('#provider').value,body={provider};
  if(!provider){setSettingsStatus('select an AI provider','ng');return}  // explicit choice required
  // The reasoning effort applies to any provider that supports it; the general model override applies
  // to the non-Bedrock providers (Bedrock keeps its own prefixed id). Blank clears either.
  body.effort=$('#ai-effort').value;
  body.language=$('#ai-language').value;  // AI output language (BE-0188); auto clears the override
  if(provider==='bedrock'){
    body.region=$('#bedrock-region').value.trim();
    body.model=$('#bedrock-model').value.trim();
    if(!body.model){setSettingsStatus('enter a Bedrock model id','ng');return}
  }else{
    body.aiModel=$('#ai-model').value.trim();
  }
  setSettingsStatus('saving…','');
  const d=await postJSON('/api/provider',body,{error:'request failed'});
  if(d.error){setSettingsStatus(d.error,'ng');return}
  // Remember this provider's just-saved values locally so switching away and back keeps them (BE-0183),
  // matching the per-provider slot the server now holds.
  provState[provider]={model:body.model||body.aiModel||'',effort:body.effort||'',region:body.region||''};
  if(provider==='api-key'){  // only the api-key provider needs the key (Bedrock uses AWS creds, ant uses its OAuth token)
    const v=$('#apikey').value.trim();
    if(v){
      let k;try{k=await postKey(v)}catch(e){k={error:'request failed'}}
      if(k.error){setSettingsStatus(k.error,'ng');return}
      $('#apikey').value='';keyState={set:true,masked:k.masked||''};renderKey();
    }
  }
  if(provider==='claude-code'){  // optional headless credential; blank leaves an interactive login in place (BE-0215)
    const v=$('#cctoken').value.trim();
    if(v){
      let t;try{t=await postCcTok(v)}catch(e){t={error:'request failed'}}
      if(t.error){setSettingsStatus(t.error,'ng');return}
      $('#cctoken').value='';ccTokState={set:true,masked:t.masked||''};renderCcTok();
    }
  }
  // persisted: true = durably saved; false = save failed (won't survive restart); null = session-only
  // (hosted deployment, no durable store). Only false warrants a warning (BE-0184).
  if(d.persisted===false){setSettingsStatus('active for this session, but could not be saved — it will reset on restart','ng');}
  else{setSettingsStatus('saved','ok');}
  refreshAiAvailability();  // a just-saved key / provider can flip the record/crawl gate live
  // The ant sign-in button reads the *server-side* active provider (d.provider==='ant'), which only
  // becomes ant once the save lands; refresh it now so "Signed in ✓" reflects the save without
  // waiting for the modal to reopen or the dropdown to toggle.
  if(provider==='ant')refreshAntLogin();
}

// ---- Admin › Server (BE-0318): a read-only view of the running server's resolved configuration, read
// each time the Admin screen opens (the server config doesn't change without a restart). Rows are
// built with the same innerHTML+esc pattern as the masked-field renders; host paths are absent from
// the payload on a hosted deployment (BE-0108), so those rows simply don't render there.
function srvRow(key,valHtml){return '<div class="srvrow"><span class="srvkey">'+esc(key)+'</span><span class="srvval">'+valHtml+'</span></div>'}
function loadServerInfo(){
  const host=$('#serverinfo-rows');if(!host)return;
  return getJSON('/api/server',{}).then(d=>{
    if(!d||!d.mode){host.innerHTML='<div class="fshint">Server info is unavailable.</div>';return}
    let h='';
    h+=srvRow('Deployment mode','<code>'+esc(d.mode)+'</code>');
    if(d.version)h+=srvRow('Version','v'+esc(d.version));
    // Bound config: the path locally, "(hosted — path hidden)" when hosted, or the no-config note.
    if(d.hasConfig){
      const cfg='config' in d?('<code>'+esc(d.config)+'</code>'):'<span class="muted">(hosted &mdash; path hidden)</span>';
      h+=srvRow('Config',cfg);
    }else{h+=srvRow('Config','<span class="muted">no config bound</span>')}
    // Config source: the Git provenance stamp when the config came from Git, else a local/upload
    // note. Mirrors the config-view provenance line (host/owner/repo @ ref → sha) for consistency.
    const src=d.configSource;
    if(src&&src.repo){
      let s='<code>'+esc([src.host,src.owner,src.repo].filter(Boolean).join('/'))+'</code>';
      if(src.ref)s+=' @ <code>'+esc(src.ref)+'</code>';
      if(src.sha)s+=' &rarr; <code>'+esc(String(src.sha).slice(0,12))+'</code>';
      h+=srvRow('Config source',s);
    }else if(d.hasConfig){h+=srvRow('Config source','<span class="muted">local file / upload</span>')}
    if(Array.isArray(d.backends)&&d.backends.length)h+=srvRow('Backends','<code>'+esc(d.backends.join(', '))+'</code>');
    if('runsDir' in d)h+=srvRow('Runs directory','<code>'+esc(d.runsDir)+'</code>');
    if('baselinesDir' in d)h+=srvRow('Baselines directory','<code>'+esc(d.baselinesDir)+'</code>');
    if(typeof d.retentionDays==='number')h+=srvRow('Trash retention',d.retentionDays>0?(d.retentionDays+' days'):'<span class="muted">disabled</span>');
    const c=d.concurrency||{};
    // cap() returns only digits or the literal "unlimited", so the row needs no escaping.
    const cap=v=>(typeof v==='number'&&v>0)?String(v):'unlimited';
    h+=srvRow('Max concurrent runs',cap(c.total)+' total &middot; '+cap(c.perUser)+' / user &middot; '+cap(c.perOrg)+' / org');
    // iOS test runner (BE-0292/BE-0318): the one row whose absence silently blocks every iOS
    // Simulator run — shown "deployed / not deployed", with the build toolchain when known and a note
    // when the bound config overrides the runner (so the bundle isn't what would run).
    const ios=d.iosRunner||{};
    let iosHtml;
    if(ios.bundled){
      let s='<span class="ok">deployed</span>';
      const bi=ios.buildInfo;
      if(bi&&(bi.xcode||bi.sdk)){
        const parts=[];if(bi.xcode)parts.push('Xcode '+esc(bi.xcode));if(bi.sdk)parts.push('SDK '+esc(bi.sdk));
        s+=' <span class="muted">(built against '+parts.join(' / ')+')</span>';
      }
      iosHtml=s;
    }else{iosHtml='<span class="muted">not deployed</span>'}
    if(ios.override)iosHtml+=' <span class="muted">&mdash; config sets an explicit testRunner</span>';
    h+=srvRow('iOS test runner',iosHtml);
    host.innerHTML=h;
  });
}
// A shortcut into one Settings entry (the AI gate's banner names the AI entry): it shows that entry
// at once, even below phone width where the header button shows the list first.
function openSettings(section){openScreen('settings',section,{detail:true})}
$('#provider').addEventListener('change',renderProv);
$('#settingssave').addEventListener('click',saveSettings);
$('#ant-login').addEventListener('click',antLogin);

// What the Settings screen reads when it opens (core's enterScreen calls this through the
// registry): the server values it shows can change under it between visits.
function enterSettings(){
  $('#apikey').value='';$('#cctoken').value='';setSettingsStatus('','');loadKey();loadCcTok();loadProv();loadScenarioSecrets();
}
registerHooks({enterSettings, loadServerInfo, loadScenarioSecrets});

export {openSettings, loadServerInfo, loadScenarioSecrets};
