// serve.theme.mjs — appearance (System / Light / Dark) and the motion helpers of the serve
// Web UI (BE-0560 unit 4). It reads the OS scheme and the user's stored choice and writes
// <html data-theme>; the motion helpers only read matchMedia / computed style. It imports
// nothing, so the shared module and the sections can both use it without a cycle.

// ---- appearance mode: System / Light / Dark ----
// The look has two modes, dark and light (serve.tokens.css). The user picks System, Light, or Dark
// from the top bar's appearance menu; the choice persists in localStorage under bajutsu-appearance.
// System follows the OS scheme live. The pre-paint inline script (serve.html.j2) already resolved
// and applied the mode before first paint; here we only wire the menu and the OS listener.
const SYS_MQ=matchMedia('(prefers-color-scheme: light)');
const APPEARANCE_KEY='bajutsu-appearance';
const APPEARANCES=['system','light','dark'];
function appearanceChoice(){
  let v=null;try{v=localStorage.getItem(APPEARANCE_KEY)}catch{/* storage may be blocked or corrupt: keep the default */}
  return APPEARANCES.includes(v)?v:'system';
}

function resolvedMode(choice){
  if(choice==='light'||choice==='dark')return choice;
  return SYS_MQ.matches?'light':'dark';
}
// Set <html data-theme> to the resolved mode and tell listeners (the embedded report, the Design
// page) the look changed.
function applyAppearance(choice){
  const mode=resolvedMode(choice);
  document.documentElement.setAttribute('data-theme',mode);
  // The resolved mode, readable on the menu button by a scenario (the <html> root has no testid).
  const btn=document.querySelector('#appearancebtn');if(btn)btn.dataset.mode=mode;
  document.documentElement.dataset.appearance=choice;
  document.querySelectorAll('#appearancemenu [data-appearance]').forEach(b=>
    b.setAttribute('aria-checked',String(b.dataset.appearance===choice)));
  document.dispatchEvent(new CustomEvent('bajutsu:theme'));
}
function setAppearance(choice){
  try{localStorage.setItem(APPEARANCE_KEY,choice)}catch{/* storage may be blocked or full: the choice just does not persist */}
  applyAppearance(choice);
}
function initAppearance(){
  applyAppearance(appearanceChoice());
  const btn=document.querySelector('#appearancebtn'),menu=document.querySelector('#appearancemenu');
  const close=()=>{menu.hidden=true;btn.setAttribute('aria-expanded','false');};
  btn.addEventListener('click',e=>{
    e.stopPropagation();
    menu.hidden=!menu.hidden;btn.setAttribute('aria-expanded',String(!menu.hidden));
  });
  menu.querySelectorAll('[data-appearance]').forEach(b=>b.addEventListener('click',()=>{
    setAppearance(b.dataset.appearance);close();
  }));
  document.addEventListener('click',e=>{if(!menu.hidden&&!menu.contains(e.target))close();});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!menu.hidden){close();btn.focus();}});
  // Only System follows the OS; an explicit Light or Dark stays put.
  const onSys=()=>{if(appearanceChoice()==='system')applyAppearance('system');};
  if(SYS_MQ.addEventListener)SYS_MQ.addEventListener('change',onSys);
  else if(SYS_MQ.addListener)SYS_MQ.addListener(onSys);
}


// Phone tier (BE-0072): below this width the single-column stack + per-view switcher take over, so
// the desktop drag-resize / tiling layouts are not applied (they have no touch equivalent and no
// room). One matchMedia, shared by the layout guards and the switcher wiring.
const NARROW_MQ=matchMedia('(max-width:640px)');

// ---- themable screen transitions (BE-0191 unit 4) ----
// JS only applies semantic state classes; the CSS (--motion-* tokens + keyframes) decides
// what they look like. Everything below is a no-op under prefers-reduced-motion, which is also the
// determinism lever (unit 5): the Playwright backend runs with reduced_motion=reduce, so in the
// dogfood every transition is instant and no condition-wait ever races an animation.
const REDUCED_MOTION=matchMedia('(prefers-reduced-motion: reduce)');
const prefersReducedMotion=()=>REDUCED_MOTION.matches;
// Read a --motion-* animation-name token off <html> (serve.tokens.css sets it); '' / 'none' means
// that transition is off, so it plays instantly.
const motionOff=tok=>{const v=getComputedStyle(document.documentElement).getPropertyValue(tok).trim();return !v||v==='none';};
// Restart-and-play an enter animation: toggling the class off, forcing a reflow, then on again lets
// the same element re-animate on a repeat (a second view switch to the same view). `tok` is the
// --motion-* enter token for this surface; if the token is `none`, skip immediately — with
// animation-name:none no animationend fires, so the class and its listener would otherwise leak.
function playEnter(el,tok){
  if(prefersReducedMotion()||motionOff(tok))return;
  el.classList.remove('is-entering');void el.offsetWidth;el.classList.add('is-entering');
  const done=e=>{if(e.target!==el)return;el.removeEventListener('animationend',done);el.classList.remove('is-entering');};
  el.addEventListener('animationend',done);
}

export {appearanceChoice, resolvedMode, applyAppearance, setAppearance, initAppearance, NARROW_MQ, REDUCED_MOTION, prefersReducedMotion, motionOff, playEnter};
