// report.js — the run report's behavior, written in the app modules' ES style (BE-0560 unit 6):
// const/let, arrow functions, and template literals, with no `var` and no per-element wiring.
// It is NOT an ES module and must never gain import/export or top-level await: the report page
// (report.html.j2) and the serve Web UI's shadow-DOM embed (serve.panels.mjs) both inline this
// file's text as a CLASSIC <script>, so it stays one self-contained script in an arrow IIFE,
// which keeps its names out of the host page's scope exactly as the old ES5 IIFE did.
// ROOT is the document when this report is its own page, or its shadow root when the serve Web UI
// embeds it inline. The embedding page names the host on the script it runs this from (via
// document.currentScript + data-report-root), so two reports side by side each find their own
// root and share no global (BE-0554). Queries and delegated listeners resolve against ROOT so
// they work inside the embed (shadow-DOM event retargeting hides inner targets from the host
// document) and unchanged on the standalone page.
(() => {
  const ME = document.currentScript;
  const HOST = ME && ME.getAttribute('data-report-root') && document.getElementById(ME.getAttribute('data-report-root'));
  const ROOT = (HOST && HOST.shadowRoot) || document;
  // document and window outlive an embed, so a listener on either carries the signal the embedding
  // page aborts once this report leaves it. Undefined on a standalone page, which needs no teardown.
  const SIGNAL = HOST ? HOST.bajutsuReportSignal : undefined;
  // serve.pure.mjs's line, repeated because this classic script can import nothing.
  function esc(s){return (s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
  ROOT.addEventListener('click', (e) => {
    let t = e.target.closest('.tab'); if(!t) return;
    let scn = t.closest('.scn'), name = t.getAttribute('data-tab');
    scn.querySelectorAll('.tab').forEach((b) => { b.classList.toggle('active', b===t); });
    scn.querySelectorAll('.panel').forEach((p) => { p.classList.toggle('active', p.getAttribute('data-panel')===name); });
  });
  // An http step's summary row opens its exchange in the Network tab (BE-0524).
  ROOT.addEventListener('click', (e) => {
    let b = e.target.closest('.nxjump'); if(!b) return;
    let scn = b.closest('.scn'); if(!scn) return;
    // One Network panel per target, each numbering its exchanges from zero.
    const panel = b.getAttribute('data-nxpanel');
    let tab = scn.querySelector(`.tab[data-tab="${panel}"]`); if(tab) tab.click();
    let nx = scn.querySelector(`.panel[data-panel="${panel}"] .nx[data-nx="${b.getAttribute('data-nx')}"]`); if(!nx) return;
    nx.open = true; nx.scrollIntoView({block: 'nearest'});
  });
  // A network request/response row expands its full settings table in the row below.
  ROOT.addEventListener('click', (e) => {
    let row = e.target.closest('tr.xrow'); if(!row) return;
    const det = row.nextElementSibling;
    if(det && det.classList.contains('nxdetail')){
      if(det.hasAttribute('hidden')){ det.removeAttribute('hidden'); row.classList.add('open'); }
      else { det.setAttribute('hidden',''); row.classList.remove('open'); }
    }
  });
  // A `group:` fold's heading toggles every row sharing its `group_id` — the body row and any
  // companion rows (alertrow/actrow/genrow) a member step also emitted.
  ROOT.addEventListener('click', (e) => {
    let btn = e.target.closest('.grouptoggle'); if(!btn) return;
    let gid = btn.getAttribute('data-group-id');
    const open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    ROOT.querySelectorAll(`tr[data-group-id="${gid}"]:not(.grouphead)`).forEach((row) => {
      if(open){ row.removeAttribute('hidden'); } else { row.setAttribute('hidden',''); }
    });
  });
  // Visual-regression baseline approval. Only works when the report is served (so the
  // POST can reach the bajutsu serve endpoint); a report opened from disk hides the button.
  if (location.protocol === 'file:') {
    ROOT.querySelectorAll('.vapprove').forEach((b) => { b.hidden = true; });
  }
  ROOT.addEventListener('click', (e) => {
    let b = e.target.closest('.vapprove'); if(!b || b.disabled) return;
    const runId = (ROOT.querySelector('[data-run-id]') || document.body).getAttribute('data-run-id');
    const sid = b.getAttribute('data-sid'), baseline = b.getAttribute('data-baseline');
    if(!runId || !sid || !baseline) return;
    b.disabled = true; b.textContent = 'Approving…';
    fetch('/api/approve', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({runId: runId, sid: sid, baseline: baseline})})
      .then((r) => { return r.json(); })
      .then((d) => {
        if(d && d.ok){ b.textContent = 'Approved ✓'; b.classList.add('done'); }
        else { b.textContent = (d && d.error) ? `Failed: ${d.error}` : 'Failed'; b.disabled = false; }
      })
      .catch(() => { b.textContent = 'Failed: request failed'; b.disabled = false; });
  });
  // Visual-regression comparator: swipe / onion / mix-blend (+ the precomputed pixel diff).
  // The mode lives as a class on the widget; the range means "wipe position" (swipe) or
  // "actual opacity" (onion); blend/diff need no slider. The handle is draggable in swipe.
  function initComparator(c){
    const stage = c.querySelector('.vcmp-stage'),
        over = c.querySelector('.vcmp-over'),
        range = c.querySelector('.vcmp-range');
    function mode(){ let m = c.className.match(/mode-(\w+)/); return m ? m[1] : 'swipe'; }
    function setMode(m){
      c.className = `vcmp mode-${m}`;
      over.style.opacity = (m === 'onion') ? (range.value / 100) : '';
      range.style.display = (m === 'swipe' || m === 'onion') ? '' : 'none';
      if(m === 'swipe') c.style.setProperty('--p', `${range.value}%`);
    }
    c.querySelectorAll('.vcmp-mode').forEach((b) => {
      b.addEventListener('click', () => {
        c.querySelectorAll('.vcmp-mode').forEach((x) => { x.classList.toggle('active', x === b); });
        setMode(b.getAttribute('data-mode'));
      });
    });
    range.addEventListener('input', () => {
      let m = mode();
      if(m === 'swipe') c.style.setProperty('--p', `${range.value}%`);
      else if(m === 'onion') over.style.opacity = range.value / 100;
    });
    function wipeTo(e){
      const r = stage.getBoundingClientRect();
      const p = Math.max(0, Math.min(100, (e.clientX - r.left) / r.width * 100));
      range.value = p; c.style.setProperty('--p', `${p}%`);
    }
    let dragging = false;
    stage.addEventListener('pointerdown', (e) => { if(mode() !== 'swipe') return; dragging = true; wipeTo(e); e.preventDefault(); });
    window.addEventListener('pointermove', (e) => { if(dragging) wipeTo(e); }, {signal: SIGNAL});
    window.addEventListener('pointerup', () => { dragging = false; }, {signal: SIGNAL});
    setMode('swipe');
  }
  ROOT.querySelectorAll('.vcmp').forEach(initComparator);
  // Rich / YAML toggle within the merged Result tab.
  ROOT.addEventListener('click', (e) => {
    let t = e.target.closest('.vt'); if(!t) return;
    let panel = t.closest('.panel'), view = t.getAttribute('data-view');
    panel.querySelectorAll('.vt').forEach((b) => { b.classList.toggle('active', b===t); });
    panel.querySelectorAll('.view').forEach((v) => {
      v.classList.toggle('active', v.classList.contains('view-'+view));
    });
  });
  ROOT.addEventListener('input', (e) => {
    if(!e.target.classList.contains('logfilter')) return;
    let panel = e.target.closest('.panel'), q = e.target.value, n = 0;
    // One case-insensitive RegExp both finds and slices on `raw`. Searching a lowercased copy and
    // slicing the original misplaces the highlight wherever lowercasing changes a character's
    // UTF-16 length (U+0130 lowercases to two code units).
    const re = q ? new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'giu') : null;
    panel.querySelectorAll('.log .ln').forEach((l) => {
      let raw = l.getAttribute('data-raw');
      if(raw === null){ raw = l.textContent; l.setAttribute('data-raw', raw); }
      if(!re){ l.textContent = raw; l.classList.remove('hide'); n++; return; }
      // Rebuild the line with each match wrapped in <mark> (highlight).
      let html = '', i = 0, m;
      re.lastIndex = 0;
      for(m = re.exec(raw); m !== null; m = re.exec(raw)){
        html += `${esc(raw.slice(i, m.index))}<mark>${esc(m[0])}</mark>`;
        i = m.index + m[0].length;
      }
      if(i === 0){ l.classList.add('hide'); l.textContent = raw; return; }
      l.classList.remove('hide'); n++;
      l.innerHTML = html + esc(raw.slice(i));
    });
    const cnt = panel.querySelector('.logcount'); if(cnt) cnt.textContent = `${n} lines`;
  });
  function onlyFailures(cb){
    ROOT.querySelectorAll('details.scn').forEach((d) => {
      const failed = d.getAttribute('data-ok')!=='true' && !d.hasAttribute('data-cancelled');
      d.style.display = (cb.checked && !failed) ? 'none' : '';
    });
  }
  function toggleAll(open){
    ROOT.querySelectorAll('details.scn').forEach((d) => { d.open = open; });
    ROOT.querySelectorAll('.grouptoggle').forEach((btn) => {
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      let gid = btn.getAttribute('data-group-id');
      ROOT.querySelectorAll(`tr[data-group-id="${gid}"]:not(.grouphead)`).forEach((row) => {
        if(open){ row.removeAttribute('hidden'); } else { row.setAttribute('hidden',''); }
      });
    });
  }
  // The header's controls, wired here rather than through inline handlers, which would resolve to
  // whichever embedded report defined its global last.
  ROOT.addEventListener('change', (e) => {
    if(e.target.getAttribute && e.target.getAttribute('data-act') === 'only-failures') onlyFailures(e.target);
  });
  ROOT.addEventListener('click', (e) => {
    let b = e.target.closest('[data-act]'); if(!b) return;
    let act = b.getAttribute('data-act');
    if(act === 'expand-all' || act === 'collapse-all') toggleAll(act === 'expand-all');
  });
  // Choosing a step tells the embedding page which one (BE-0554), which moves its action pane and
  // its address. `composed` carries the event out of the shadow root; a standalone page ignores it.
  ROOT.addEventListener('click', (e) => {
    let row = e.target.closest('tr[data-step]'); if(!row) return;
    // The video overlay's cloned rows sit outside any scenario, so they name no step.
    let scn = row.closest('details.scn'); if(!scn) return;
    row.dispatchEvent(new CustomEvent('bajutsu:step-select', {bubbles: true, composed: true, detail: {
      scenario: scn.getAttribute('data-scenario'),
      step: row.getAttribute('data-step'),
      ok: !row.classList.contains('ng')
    }}));
  });
  // Element viewer: clicking a step's screenshot (or its "tree" button) opens that step's
  // captured accessibility elements in an overlay — embedded in the page, so it works offline
  // (no new tab). The step's own info is shown above the element table; ◀ / ▶ (and the
  // ← / → keys) walk the steps of the *current scenario only*, wrapping around at the ends.
  const tv = ROOT.getElementById('tv');
  const tvBody = tv && tv.querySelector('.tv-body');
  const tvStep = tv && tv.querySelector('.tv-step');
  const tvInput = tv && tv.querySelector('.tvfilter');
  const tvCount = tv && tv.querySelector('.tvcount');
  // The step "view" cells with embedded element data within one scenario, in document order.
  function tvScopeFor(host){
    let scn = host.closest('details.scn') || ROOT;
    return [...scn.querySelectorAll('td.ev')].filter((td) => {
      return td.querySelector('.treebtn');
    });
  }
  // Every step's tree travels in one gzipped block (tree_store.py), since a page opened from
  // file:// cannot fetch elements.json. It is inflated once, when a viewer first needs it.
  let treeData = null;
  function loadTrees(){
    if(!treeData){
      treeData = (async () => {
        const b64 = ROOT.querySelector('.treeblob').textContent;
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
        return JSON.parse(await new Response(stream).text());
      })();
    }
    return treeData;
  }
  // One stored tree as the viewer's table. Cells are set as text, so app content is never markup.
  function tvTable(data, index){
    const [sw, sh, rows] = data.trees[index];
    const table = document.createElement('table'); table.className = 'tvtbl';
    if(sw && sh){ table.dataset.sw = sw; table.dataset.sh = sh; }
    const head = table.createTHead().insertRow();
    ['id', 'label', 'value', 'traits', 'frame'].forEach((name) => {
      const th = document.createElement('th'); th.textContent = name; head.appendChild(th);
    });
    const body = table.createTBody();
    rows.forEach((i) => {
      const [id, label, value, traits, frame, x, y, w, h] = data.rows[i];
      const tr = body.insertRow();
      if(x !== undefined){ tr.className = 'tvrow'; Object.assign(tr.dataset, {x, y, w, h}); }
      [[id, 'tvid'], [label], [value], [traits, 'tvtr'], [frame, 'tvfr']].forEach(([text, cls]) => {
        const td = tr.insertCell(); td.textContent = text; if(cls) td.className = cls;
      });
    });
    return table;
  }
  // Bumped on every open and close, so a tree that resolves late never lands on another step.
  let tvShown = 0;
  let tvScope = [];   // hosts in the currently shown scenario — the loop the arrows walk
  let tvIndex = -1;
  // Screen extent (points) of the currently shown step, used to map an element's frame
  // onto the screenshot. Seeded from the element bounding box, refined from the shot's
  // real pixel size (see tvOpen) so a long scrolling list doesn't distort the mapping.
  let tvScreenW = NaN, tvScreenH = NaN;
  function tvHighlight(tr){
    let hl = tvBody && tvBody.querySelector('.tv-hl'); if(!hl) return;
    let x = parseFloat(tr.getAttribute('data-x')), y = parseFloat(tr.getAttribute('data-y'));
    let w = parseFloat(tr.getAttribute('data-w')), h = parseFloat(tr.getAttribute('data-h'));
    if(!(tvScreenW > 0) || !(tvScreenH > 0) || isNaN(x) || isNaN(y)){ hl.hidden = true; return; }
    hl.style.left = `${x / tvScreenW * 100}%`;
    hl.style.top = `${y / tvScreenH * 100}%`;
    hl.style.width = `${Math.max(0, w / tvScreenW * 100)}%`;
    hl.style.height = `${Math.max(0, h / tvScreenH * 100)}%`;
    hl.hidden = false;
  }
  function tvUnhighlight(){ let hl = tvBody && tvBody.querySelector('.tv-hl'); if(hl) hl.hidden = true; }
  function tvFilter(q){
    if(!tvBody) return;
    tvUnhighlight();
    q = q.toLowerCase(); let n = 0;
    tvBody.querySelectorAll('tbody tr').forEach((r) => {
      const hit = !q || r.textContent.toLowerCase().indexOf(q) !== -1;
      r.style.display = hit ? '' : 'none'; if(hit) n++;
    });
    if(tvCount) tvCount.textContent = `${n} ${n === 1 ? 'element' : 'elements'}`;
  }
  function tvClose(){ if(tv){ tvShown++; tv.classList.remove('open'); if(tvBody) tvBody.innerHTML = ''; tvScope = []; tvIndex = -1; } }
  // Step by ±1 within the scenario, wrapping at the ends (no-op for a single-step scenario).
  function tvGo(delta){
    if(tvScope.length < 2) return;
    tvOpen(tvScope[(tvIndex + delta + tvScope.length) % tvScope.length]);
  }
  // The step-info band above the element table: step number, result/action badges and
  // the tokenized detail, cloned from the step's own row.
  function tvBuildStep(host){
    if(!tvStep) return;
    tvStep.innerHTML = '';
    let row = host.closest('tr.srow');
    if(!row){ tvStep.hidden = true; return; }
    const cells = row.children;
    let num = cells[0] ? cells[0].textContent.trim() : '';
    if(num){ let n = document.createElement('span'); n.className = 'tv-stepnum'; n.textContent = `step ${num}`; tvStep.appendChild(n); }
    const rb = cells[1] && cells[1].querySelector('.exst'); if(rb) tvStep.appendChild(rb.cloneNode(true));
    const ab = cells[2] && cells[2].querySelector('.act'); if(ab) tvStep.appendChild(ab.cloneNode(true));
    if(cells[3]){ const d = document.createElement('span'); d.className = 'tv-stepdesc'; d.innerHTML = cells[3].innerHTML; tvStep.appendChild(d); }
    // The `at` cell can hold two buttons (start + end, no separator between them) for a step
    // with a visible duration — take the start button's own text so the band shows one instant,
    // not "1.5s→2.6s" run together. Bare text (network/skip rows) still falls through as-is.
    const atCell = cells[4], atJump = atCell && atCell.querySelector('.stepjump');
    const at = atJump ? atJump.textContent.trim() : (atCell ? atCell.textContent.trim() : '');
    if(at){ let a = document.createElement('span'); a.className = 'tv-stepat muted'; a.textContent = at; tvStep.appendChild(a); }
    tvStep.hidden = false;
  }
  function tvOpen(host){
    if(!host || !tv || !tvBody) return;
    const treeBtn = host.querySelector('.treebtn'); if(!treeBtn) return;
    const shown = ++tvShown;
    tvScope = tvScopeFor(host);
    tvIndex = tvScope.indexOf(host);
    tvBuildStep(host);
    tvBody.innerHTML = '';
    // Show the step's screenshot beside its elements so the two can be read together;
    // hovering an element row highlights its frame on the shot (tv-hl overlay). The screenshot
    // stays fixed; only the element list scrolls, with the ◀ / ▶ controls pinned beneath it.
    let shot = host.querySelector('img.shot'), imEl = null;
    const sd = document.createElement('div'); sd.className = 'tv-shot';
    if(shot){
      const frame = document.createElement('div'); frame.className = 'tv-shotframe';
      imEl = document.createElement('img'); imEl.alt = 'step screenshot';
      imEl.src = shot.getAttribute('src');
      imEl.style.cursor = 'zoom-in';  // click the viewer's screenshot to enlarge it full-screen
      imEl.addEventListener('click', (e) => { e.stopPropagation(); openImg(imEl.getAttribute('src')); });
      let hl = document.createElement('div'); hl.className = 'tv-hl'; hl.hidden = true;
      frame.appendChild(imEl); frame.appendChild(hl); sd.appendChild(frame);
    }
    tvBody.appendChild(sd);
    // Element list (scrolls internally) with the step-nav bar pinned below it.
    let main = document.createElement('div'); main.className = 'tv-main';
    const tree = document.createElement('div'); tree.className = 'tv-tree';
    tree.addEventListener('mouseover', (e) => { const tr = e.target.closest('tr.tvrow'); if(tr) tvHighlight(tr); });
    tree.addEventListener('mouseleave', tvUnhighlight);
    main.appendChild(tree);
    const nav = document.createElement('div'); nav.className = 'tv-treenav';
    function navBtn(cls, glyph, label, delta){
      let btn = document.createElement('button'); btn.type = 'button';
      btn.className = 'tv-nav ' + cls; btn.textContent = glyph;
      btn.setAttribute('aria-label', label); btn.title = `${label} (${delta < 0 ? '←' : '→'})`;
      btn.disabled = tvScope.length < 2;  // nothing to loop through in a single-step scenario
      btn.addEventListener('click', () => { tvGo(delta); });
      return btn;
    }
    nav.appendChild(navBtn('tv-prev', '◀', 'previous step', -1));
    // current position / total steps in this scenario, between the arrows
    const pos = document.createElement('span'); pos.className = 'tv-pos';
    pos.textContent = `${tvIndex + 1}/${tvScope.length}`;
    nav.appendChild(pos);
    nav.appendChild(navBtn('tv-next', '▶', 'next step', 1));
    main.appendChild(nav);
    tvBody.appendChild(main);
    tvScreenW = tvScreenH = NaN;
    loadTrees().then((data) => {
      if(shown !== tvShown) return;
      const tbl = tvTable(data, Number(treeBtn.dataset.tree));
      tree.appendChild(tbl);
      // Seed the screen extent from the element bounding box, then refine: derive the
      // device scale from the width (which rarely scrolls) and recompute the height.
      tvScreenW = parseFloat(tbl.dataset.sw);
      tvScreenH = parseFloat(tbl.dataset.sh);
      if(imEl){
        const refine = () => {
          if(imEl.naturalWidth > 0 && tvScreenW > 0){
            const scale = Math.max(1, Math.round(imEl.naturalWidth / tvScreenW));
            tvScreenW = imEl.naturalWidth / scale;
            tvScreenH = imEl.naturalHeight / scale;
          }
        };
        if(imEl.complete) refine(); else imEl.addEventListener('load', refine);
      }
      tvFilter(tvInput ? tvInput.value : '');
    }).catch(() => {
      if(shown !== tvShown) return;
      // The step's own file stays reachable, whether the browser or the embedded data is at fault.
      const link = document.createElement('a');
      link.href = treeBtn.dataset.href; link.target = '_blank'; link.rel = 'noopener';
      link.textContent = typeof DecompressionStream === 'undefined'
        ? 'open elements.json (this browser cannot show the embedded tree)'
        : 'open elements.json (the embedded tree could not be read)';
      tree.appendChild(link);
    });
    if(tvInput) tvInput.value = '';
    if(tvCount) tvCount.textContent = '';
    tv.classList.add('open');
  }
  // The "tree" button or a step screenshot opens the element viewer (the step's screenshot beside
  // its elements, with ◀ / ▶ and ← / → to walk the scenario's steps).
  ROOT.addEventListener('click', (e) => {
    let b = e.target.closest('.treebtn') || e.target.closest('.shot'); if(!b) return;
    tvOpen(b.closest('td.ev') || b.parentNode);
  });
  if(tv){
    tv.addEventListener('click', (e) => { if(e.target === tv) tvClose(); });  // backdrop only
    const tvX = tv.querySelector('.tv-close'); if(tvX) tvX.addEventListener('click', tvClose);
    if(tvInput) tvInput.addEventListener('input', (e) => { tvFilter(e.target.value); });
    document.addEventListener('keydown', (e) => {
      if(!tv.classList.contains('open')) return;
      if(imgz && imgz.classList.contains('open')) return;  // the enlarged screenshot handles its own keys
      if(e.key === 'Escape'){ tvClose(); return; }
      // While typing in the filter, let ← / → move the text cursor instead of navigating.
      if(ROOT.activeElement === tvInput && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) return;
      if(e.key === 'ArrowLeft'){ e.preventDefault(); tvGo(-1); }
      else if(e.key === 'ArrowRight'){ e.preventDefault(); tvGo(1); }
    }, {signal: SIGNAL});
  }
  // Inside the element viewer, clicking the screenshot enlarges it full-screen (a plain lightbox).
  // ← / → walk the scenario's steps' screenshots: they drive the viewer underneath (tvGo) and the
  // lightbox mirrors its screenshot, so the two stay in sync and closing it lands on that step.
  // The backdrop or Esc closes it.
  const imgz = ROOT.getElementById('imgz'), imgzImg = imgz && imgz.querySelector('img');
  function openImg(src){ if(imgz && imgzImg && src){ imgzImg.src = src; imgz.classList.add('open'); } }
  function closeImg(){ if(imgz){ imgz.classList.remove('open'); if(imgzImg) imgzImg.removeAttribute('src'); } }
  function imgzSync(){ const im = ROOT.querySelector('#tv .tv-shot img'); if(im && imgzImg) imgzImg.src = im.getAttribute('src'); }
  if(imgz){
    imgz.addEventListener('click', closeImg);
    document.addEventListener('keydown', (e) => {
      if(!imgz.classList.contains('open')) return;
      if(e.key === 'Escape'){ closeImg(); return; }
      if(e.key === 'ArrowLeft'){ e.preventDefault(); tvGo(-1); imgzSync(); }
      else if(e.key === 'ArrowRight'){ e.preventDefault(); tvGo(1); imgzSync(); }
    }, {signal: SIGNAL});
  }
  // Video expand overlay: enlarges a scenario's recording in a
  // modal, with that scenario's step list cloned beside it, synced the same way the compact
  // view already is. `videoHome` (declared with the per-player setup loop below) is how the
  // moved <video> finds its way back to its own player on close.
  const vz = ROOT.getElementById('vz');
  const vzVideoSlot = vz && vz.querySelector('.vz-video');
  const vzStepsEl = vz && vz.querySelector('.vz-steps');
  const vzTabsEl = vz && vz.querySelector('.vz-tabs');
  const vzCamSlot = vz && vz.querySelector('.vz-cam');
  let vzCam = null;             // {v, home}: the webcam clip riding beside the enlarged recording
  let vzActive = null;          // the <video> currently mounted inside the modal
  let vzUntrack = null;         // unbinds vzActive's playhead tracker (trackPlayhead) on swap/close
  let vzStepClick = null;       // the click listener bound to vzStepsEl, removed on rebuild/close
  // The webcam clip (BE-0572) joins the enlarged view beside the screen recording, so both can be
  // watched large. It is moved, not cloned, like the recording itself, so the sync group's video
  // element stays the same one and keeps following the playhead.
  function vzCamMount(scn){
    if(!vzCamSlot || !scn) return;
    const home = scn.querySelector('.player[data-kind="webcam"]');
    const cv = home && home.querySelector('video');
    if(!cv) return;
    vzCamSlot.appendChild(cv);
    const cctl = home.querySelector('.vctl');
    if(cctl) vzCamSlot.appendChild(cctl);
    vzCamSlot.classList.add('on');
    home.hidden = true;
    vzCam = {v: cv, home: home};
  }
  function vzCamRestore(){
    if(!vzCam) return;
    vzCam.home.appendChild(vzCam.v);
    const cctl = vzCamSlot && vzCamSlot.querySelector('.vctl');
    if(cctl) vzCam.home.appendChild(cctl);
    vzCam.home.hidden = false;
    if(vzCamSlot) vzCamSlot.classList.remove('on');
    const scn = vzCam.home.closest('.scn');
    vzCam = null;
    if(scn) syncResultHeight(scn);
  }
  // Puts vzActive's video back in its own player and clears the modal's own listener/state.
  // Idempotent (a no-op once vzActive is already null), so both vzMount and vzClose can call it.
  function vzRestore(){
    if(!vzActive) return;
    if(vzUntrack){ vzUntrack(); vzUntrack = null; }
    const home = videoHome.get(vzActive);
    if(home){
      home.appendChild(vzActive);
      // The player's own `.vctl` moved into the modal alongside its video (vzMount, below) so the
      // enlarged view keeps play/pause and the scrubber — move it back too, in the same order.
      let vctl = vzVideoSlot && vzVideoSlot.querySelector('.vctl');
      if(vctl){
        let x = vctl.querySelector('.vexpand'); if(x) x.hidden = false;
        home.appendChild(vctl);
      }
      home.hidden = false;
      // Hiding/showing a player changes `.players`' own height (BE-0428 stacks them), so the
      // Result view's height bound (syncResultHeight, below) needs recomputing against it.
      let scn = home.closest('.scn');
      if(scn) syncResultHeight(scn);
    }
    vzActive = null;
  }
  // Clones this player's own step rows into `.vz-steps` and wires them to `vzActive`, mirroring
  // the compact view's row-click-seeks and timeupdate-highlights behavior (below).
  function vzBuildSteps(player){
    if(!vzStepsEl) return;
    if(vzStepClick){ vzStepsEl.removeEventListener('click', vzStepClick); vzStepClick = null; }
    vzStepsEl.innerHTML = '';
    let scn = player.closest('.scn');
    let target = player.getAttribute('data-target') || '';
    let mine = rowsFor(scn, target);
    const cloneRows = [];
    let anyCloned = false;
    // A COMPANION_CLASSES row (alertrow/actrow/genrow) belongs to the srow it immediately
    // follows — clone it alongside, in the same order, or the clone loses that context.
    const COMPANION_CLASSES = ['alertrow', 'actrow', 'genrow'];
    // `rich()` (report.html.j2) renders up to three `.steps-sec` blocks per scenario — `setup`,
    // the scenario's own steps, `cleanup` — each its own `.deflbl` heading and its own `.sttbl`
    // whose row numbers restart at 0. Flattening all three into one table would run those numbers
    // together (two different steps both "0") and drop which phase is which; cloning one
    // `.vz-sttbl` per section, carrying its own `.deflbl` text, keeps that structure.
    const sections = scn ? [...scn.querySelectorAll('.steps-sec')] : [];
    sections.forEach((section) => {
      const srcTable = section.querySelector('table.sttbl');
      if(!srcTable) return;
      // A step that never ran (execution stopped at an earlier failure) renders as `tr.skip`, not
      // `tr.srow` — `rowsFor` alone would silently drop it from the clone, unlike the compact
      // table, which shows it inline. `rows.py` never threads a `target` through a skip row (it
      // precedes whichever target would have run it), so it can't be scoped to one player's own
      // tab; walking every `tr.srow` / `tr.skip` in this section's own document order — keeping
      // this player's own `srow`s and every `skip` — reproduces what the compact view shows, just
      // filtered to this player's own executed steps.
      const candidates = [...srcTable.querySelectorAll('tr.srow[data-target], tr.skip[data-target]')];
      const tbody = document.createElement('tbody');
      candidates.forEach((r) => {
        const isMine = r.classList.contains('skip') || mine.indexOf(r) !== -1;
        if(!isMine) return;
        const clone = r.cloneNode(true);
        // Empty (not remove) the screenshot/element-tree cell: `.sttbl` lays its columns out by
        // `:nth-child`, so removing the cell would shift every later column into the wrong slot.
        // Emptying it drops the `.shot`/`.treebtn` markers that would otherwise reopen the
        // Element Viewer (`.tv`) on top of this modal, and the existing `td:empty{display:none}`
        // rule hides the now-blank cell.
        const evCell = clone.querySelector('td.ev');
        if(evCell) evCell.textContent = '';
        // `.grouptoggle`'s click handler is delegated globally by `data-group-id` — leaving this
        // attribute on a clone would let a click on the compact view's fold heading toggle the
        // clone's rows too. Stripping it here (and below, on companion rows) rules that out.
        clone.removeAttribute('data-group-id');
        // The modal has no fold control of its own — `.grouphead` never clones (it carries
        // neither `srow` nor `skip`), so a row left `hidden` here would be unreachable, not
        // merely folded. Always show it, regardless of the compact view's own fold state.
        clone.hidden = false;
        tbody.appendChild(clone);
        anyCloned = true;
        if(r.classList.contains('srow')) cloneRows.push(clone);
        let sib = r.nextElementSibling;
        while(sib && COMPANION_CLASSES.some((c) => { return sib.classList.contains(c); })){
          const sibClone = sib.cloneNode(true);
          sibClone.removeAttribute('data-group-id');
          sibClone.hidden = false;
          tbody.appendChild(sibClone);
          sib = sib.nextElementSibling;
        }
      });
      if(!tbody.children.length) return;
      const deflbl = section.querySelector('.deflbl');
      if(deflbl){
        let label = document.createElement('span');
        label.className = 'deflbl';
        label.textContent = deflbl.textContent;
        vzStepsEl.appendChild(label);
      }
      const table = document.createElement('table');
      table.className = 'sttbl vz-sttbl';
      // `.sttbl`'s own `display:block` / `display:grid` rules (report.css) strip the implicit
      // table roles, which is why report.html.j2 sets them explicitly — the clone must too, or
      // the cloned rows' own `role="row"` ends up with no owner.
      table.setAttribute('role', 'table');
      tbody.setAttribute('role', 'rowgroup');
      table.appendChild(tbody);
      vzStepsEl.appendChild(table);
    });
    // Bail only once nothing at all was cloned — not on `!mine.length` alone. A target whose every
    // step was skipped (another target failed first) still has no `srow` of its own, but the
    // scenario's shared `skip` rows still belong in its modal, the same way the compact table
    // shows them regardless of which target was next in line.
    if(!anyCloned) return;
    vzStepClick = (e) => {
      if(!vzActive) return;
      const jump = e.target.closest('.stepjump');
      if(jump){
        e.stopPropagation();
        const jt = parseFloat(jump.getAttribute('data-t'));
        if(!isNaN(jt)) vzActive.currentTime = jt;
        return;
      }
      if(e.target.closest('a')) return;
      let row = e.target.closest('tr.srow');
      if(!row) return;
      // Same target as the compact view's row click: the step's action.
      let t = rowSwitchTime(row);
      if(!isNaN(t)) vzActive.currentTime = t;
    };
    vzStepsEl.addEventListener('click', vzStepClick);
    let lastCur = null;
    // Toggles every clone on each call rather than only on a change: a clone copies the compact
    // row's own `playing` class, so the first call has to clear it even when nothing is playing.
    vzUntrack = trackPlayhead(vzActive, (t) => {
      let cur = pickPlayingRow(cloneRows, t);
      cloneRows.forEach((r) => { r.classList.toggle('playing', r === cur); });
      if(cur !== lastCur){ lastCur = cur; if(cur) scrollIntoBox(vzStepsEl, cur); }
    });
    // Paint the current position straight away, rather than waiting for the first frame or event.
    const initial = pickPlayingRow(cloneRows, vzActive.currentTime);
    cloneRows.forEach((r) => { r.classList.toggle('playing', r === initial); });
  }
  // Moves `player`'s own <video> — and its `.vctl` control bar, so play/pause and the scrubber
  // come along — into the modal, restoring whichever one was there before. Exactly one recording
  // ever sits inside `.vz-video` at a time.
  function vzMount(player){
    vzRestore();
    let v = player.querySelector('video'), vctl = player.querySelector('.vctl');
    if(!v || !vzVideoSlot) return;
    vzVideoSlot.appendChild(v);
    if(vctl){
      // The moved bar's own `.vexpand` would find no `.player` ancestor to open (it now sits in
      // the modal it already opened) — hide it rather than leave a button that does nothing.
      let x = vctl.querySelector('.vexpand'); if(x) x.hidden = true;
      vzVideoSlot.appendChild(vctl);
    }
    player.hidden = true;
    vzActive = v;
    vzBuildSteps(player);
  }
  function vzClose(){
    vzRestore();
    vzCamRestore();
    if(vzStepClick && vzStepsEl){ vzStepsEl.removeEventListener('click', vzStepClick); vzStepClick = null; }
    if(vzStepsEl) vzStepsEl.innerHTML = '';
    if(vzTabsEl){ vzTabsEl.innerHTML = ''; vzTabsEl.hidden = true; }
    if(vz) vz.classList.remove('open');
  }
  // A single-target scenario has one `.player`; a multi-target one (BE-0428) has several, and
  // gets a tab per target so the modal can show one recording at a time.
  function vzOpen(player){
    if(!vz) return;
    let scn = player.closest('.scn');
    const players = scn ? [...scn.querySelectorAll('.player:not([data-kind="webcam"])')] : [player];
    if(vzTabsEl){
      vzTabsEl.innerHTML = '';
      if(players.length > 1){
        vzTabsEl.hidden = false;
        players.forEach((p) => {
          let tab = document.createElement('button');
          tab.type = 'button';
          tab.className = 'vz-tab' + (p === player ? ' active' : '');
          tab.textContent = p.getAttribute('data-target') || 'primary';
          tab.addEventListener('click', () => {
            vzTabsEl.querySelectorAll('.vz-tab').forEach((b) => { b.classList.toggle('active', b === tab); });
            vzMount(p);
          });
          vzTabsEl.appendChild(tab);
        });
      } else {
        vzTabsEl.hidden = true;
      }
    }
    vzMount(player);
    vzCamRestore();
    vzCamMount(scn);
    vz.classList.add('open');
  }
  ROOT.addEventListener('click', (e) => {
    let b = e.target.closest('.vexpand'); if(!b) return;
    let player = b.closest('.player'); if(!player) return;
    vzOpen(player);
  });
  if(vz){
    vz.addEventListener('click', (e) => { if(e.target === vz) vzClose(); });  // backdrop only
    const vzX = vz.querySelector('.vz-close'); if(vzX) vzX.addEventListener('click', vzClose);
    document.addEventListener('keydown', (e) => {
      if(!vz.classList.contains('open')) return;
      if(tv && tv.classList.contains('open')) return;      // .tv handles its own Escape
      if(imgz && imgz.classList.contains('open')) return;   // .imgz handles its own Escape
      if(e.key === 'Escape') vzClose();
    }, {signal: SIGNAL});
  }
  // Custom player chrome: a slim bar below the recording (play/pause, scrubber, time),
  // so the controls never overlay the video frame the way the native HTML5 controls do.
  function fmtT(t){
    if(!isFinite(t) || t < 0) t = 0;
    let m = Math.floor(t / 60), s = Math.floor(t % 60);
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  }
  // Bound the Result view to the recording's height so the steps list scrolls within its
  // own container (instead of pushing the page) and ends level with the player; the
  // expectations footer then pins to the bottom of that bound. Cleared when there is no
  // recording or the card is collapsed (so the layout falls back to its natural flow).
  function syncResultHeight(scn){
    // `.players` (BE-0428) wraps every video a multi-target scenario shows, stacked — bound to its
    // combined height, not just the first one's, so the steps list doesn't overflow past a second
    // or third player underneath it.
    let player = scn.querySelector('.players') || scn.querySelector('.player');
    const wrap = scn.querySelector('.rich-wrap');
    if(!wrap) return;
    if(!player){ wrap.style.maxHeight = ''; return; }
    const pr = player.getBoundingClientRect();
    if(pr.height < 80){ wrap.style.maxHeight = ''; return; }   // collapsed / metadata not loaded yet
    let h = pr.bottom - wrap.getBoundingClientRect().top;
    wrap.style.maxHeight = h > 120 ? h + 'px' : '';
  }
  function syncAllHeights(){ ROOT.querySelectorAll('.scn').forEach(syncResultHeight); }
  window.addEventListener('resize', syncAllHeights, {signal: SIGNAL});
  ROOT.querySelectorAll('details.scn').forEach((d) => {
    d.addEventListener('toggle', () => { if(d.open) syncResultHeight(d); });
  });
  // Which declared target names this scenario's *other* players (BE-0428's extra targets, tagged
  // on their own `Artifact`) already claim — everything a row could carry that is NOT the
  // primary's own name. The primary's own player is always `data-target=""` (an `Artifact`'s
  // `target` is only ever set for an *extra* target — see `artifact.py`), but a row's own
  // `data-target` is the scenario's declared target name for every step, primary included, once
  // the scenario declares two or more (`StepRunner` never leaves it blank past that point — only a
  // scenario declaring none at all leaves every row `""` too, the case this set stays empty for).
  // So a row belongs to the primary's player exactly when its own target is *not* one of these.
  function ownedTargets(scn){
    let owned = {};
    if(scn){
      scn.querySelectorAll('.player').forEach((q) => {
        let t = q.getAttribute('data-target') || '';
        if(t) owned[t] = true;
      });
    }
    return owned;
  }
  // The webcam player (BE-0572) owns no step rows: it has no target of its own, so without this it
  // would read as the primary's player and claim every row the primary owns.
  function isCam(p){ return p.getAttribute('data-kind') === 'webcam'; }
  function rowsFor(scn, target){
    let owned = ownedTargets(scn);
    return [...(scn ? scn.querySelectorAll('tr.srow[data-target]') : [])].filter(
      (r) => {
        const rt = r.getAttribute('data-target') || '';
        return target ? rt === target : !owned[rt];
      }
    );
  }
  // Every scenario's videos share one group here (BE-0428): keyed by the `.scn` element, so a
  // click, seek, or play/pause on any one of a multi-target scenario's recordings can find its
  // siblings and follow — the group is looked up live inside each player's own listeners below,
  // not captured at setup time, so it already holds every player by the time any of them fires.
  const scnGroups = new Map();
  // The expand overlay (`.vz` below) moves a player's own <video> out of it rather than cloning
  // it, so it can find its way back on close — this map remembers each video's own home player.
  const videoHome = new WeakMap();
  ROOT.querySelectorAll('.player').forEach((p) => {
    let v = p.querySelector('video'), btn = p.querySelector('.vplay');
    const seek = p.querySelector('.vseek'), time = p.querySelector('.vtime');
    let marks = p.querySelector('.vmarks'), segs = p.querySelector('.vsegs'), scn = p.closest('.scn');
    const knob = p.querySelector('.vknob');
    // This player's own declared target ("" for the primary/single-target case) and how many
    // seconds ahead of the *first* video in this scenario its own recording started — never the
    // raw wall-clock instant itself (the server deliberately never sends one; see `_videos` in
    // panels.py). `syncSiblings` below turns that small delta into "the same moment, on a sibling
    // video's own timeline" (BE-0428).
    let target = p.getAttribute('data-target') || '';
    let offset = parseFloat(p.getAttribute('data-offset')); if(isNaN(offset)) offset = 0;
    // This player's own rows (`rowsFor`, above) — every row naming this exact target, or, for the
    // primary's own player, every row no *other* player already claims. Scoping ticks/bands/
    // highlighting to these — instead of every row in the scenario — is what keeps a second
    // target's steps off the first target's scrubber and vice versa.
    function myRows(){ return isCam(p) ? [] : rowsFor(scn, target); }
    if(scn){
      let group = scnGroups.get(scn);
      if(!group){ group = []; scnGroups.set(scn, group); }
      group.push({v: v, offset: offset});
    }
    function moveKnob(){
      if(!knob || !isFinite(v.duration) || v.duration <= 0) return;
      knob.style.left = `${Math.max(0, Math.min(100, v.currentTime / v.duration * 100))}%`;
    }
    if(v) videoHome.set(v, p);   // WeakMap.set(null, …) throws, so guard the missing-video case
    if(!v || !btn || !seek || !time) return;
    // `.is-live` glows the player frame itself while its recording is actually playing. A
    // multi-target scenario's stacked recordings play in lockstep (`syncSiblings` below, BE-0428),
    // so several can glow at once — what it marks is a recording still running as opposed to one
    // already ended or paused, alongside `.playing` on the step row.
    function paint(){
      btn.textContent = v.paused ? '▶' : '❚❚';
      p.classList.toggle('is-live', !v.paused);
      // `.has-live` on `.scn` just gates the step row's pulse (tr.srow.playing, report.css) to
      // "some recording is actually running" — `.playing` itself is never cleared (it only moves
      // to a new row on `timeupdate`), so without this the last-matched row would keep animating
      // forever once every recording in the scenario has paused or ended.
      if(scn) scn.classList.toggle('has-live',
        [...scn.querySelectorAll('.player video')].some((x) => !x.paused));
    }
    function clock(){ time.textContent = fmtT(v.currentTime) + ' / ' + fmtT(v.duration); }
    // Carry this video's play/pause state and playhead onto every sibling recording in the same
    // scenario (BE-0428): every player's own `offset` (server-computed, BE-0428's `_videos`) is
    // relative to the same first video, so subtracting this one's own offset and adding a
    // sibling's converts "this instant" into "the same moment, on the sibling's own timeline" —
    // never by way of a raw wall-clock instant (see the `offset` field's own comment above).
    //
    // `v._synced` guards against exactly the feedback loop that clamping otherwise creates: two
    // recordings rarely span the same wall-clock range (one target's steps often finish before the
    // other's start), so a moment past a sibling's own end/start clamps to its boundary — a value
    // that does *not* map back to the instant that produced it. Without the guard, that sibling's
    // own `seeked` would call this function again, "correct" *this* video from the very position
    // the viewer just set, and the two would fight over it. Marking a sibling `_synced` right before
    // giving it a new position or play state means its own resulting event finds the flag, clears
    // it, and returns without propagating — the sibling's echo is absorbed, not relayed.
    function syncSiblings(){
      if(v._synced){ v._synced = false; return; }
      if(!scn) return;
      let group = scnGroups.get(scn);
      if(!group || group.length < 2) return;
      // A position is `wallClock - anchor` (the same subtraction `video_seconds` in panels.py
      // uses for a step's own `data-t`), so the wall-clock instant behind *this* video's current
      // position is `currentTime + offset` (offset already being `thisAnchor - referenceAnchor`),
      // and a sibling's own position at that same instant is that instant minus the sibling's own
      // offset — `currentTime + offset - sib.offset`, not the other sign.
      const wallClock = v.currentTime + offset;
      const playing = !v.paused;
      group.forEach((sib) => {
        if(sib.v === v) return;
        let t = wallClock - sib.offset;
        t = isFinite(sib.v.duration) && sib.v.duration > 0 ? Math.max(0, Math.min(sib.v.duration, t)) : Math.max(0, t);
        if(Math.abs(sib.v.currentTime - t) > 0.08){ sib.v._synced = true; sib.v.currentTime = t; }
        if(playing && sib.v.paused){ sib.v._synced = true; sib.v.play().catch(() => {}); }
        else if(!playing && !sib.v.paused){ sib.v._synced = true; sib.v.pause(); }
      });
    }
    function bands(){
      // The `setup` band runs from the recording's start to the first main step (or, lacking
      // one, its own last step); the `cleanup` band runs from its first step to the recording's
      // end — an approximation (steps mark starts, not phase boundaries) good enough to show
      // roughly where setup/teardown sit relative to the scenario's own steps.
      if(!segs || !scn || !isFinite(v.duration) || v.duration <= 0) return;
      let setup = [], main = [], cleanup = [];
      myRows().forEach((r) => {
        let t = parseFloat(r.getAttribute('data-t')); if(isNaN(t)) return;
        const phase = r.getAttribute('data-phase');
        (phase === 'setup' ? setup : phase === 'cleanup' ? cleanup : main).push(t);
      });
      let html = '';
      // Decorative only (pointer-events:none, see report.css) — no title, since a band is never
      // a hit-test target for the browser to hang a tooltip on.
      function band(cls, from, to){
        if(to == null || from == null || to <= from) return;
        const l = Math.max(0, Math.min(100, from / v.duration * 100));
        let w = Math.max(0, Math.min(100 - l, (to - from) / v.duration * 100));
        html += `<span class="vseg ${cls}" style="left:${l.toFixed(3)}%;width:${w.toFixed(3)}%"></span>`;
      }
      if(setup.length) band('vseg-setup', 0, main.length ? main[0] : setup[setup.length - 1]);
      if(cleanup.length) band('vseg-cleanup', cleanup[0], v.duration);
      segs.innerHTML = html;
    }
    function ticks(){
      // One mark per executed step, placed at its recording offset (data-t seconds). A step
      // whose end reads differently from its start (data-t-end, the same threshold rows.py used
      // to decide whether to show a separate jump button) draws as a short bar spanning the two
      // instead of a single line, so the start/end an action took is visible on the scrubber
      // itself, not only in the step row's own jump buttons. Each carries a hover bubble (step
      // number + time, or time range) and seeks to the start on click.
      if(!marks || !scn || !isFinite(v.duration) || v.duration <= 0) return;
      let html = '';
      myRows().forEach((r) => {
        let t = parseFloat(r.getAttribute('data-t')); if(isNaN(t)) return;
        let endAttr = r.getAttribute('data-t-end');
        let tEnd = endAttr !== null ? parseFloat(endAttr) : NaN;
        const pct = Math.max(0, Math.min(100, t / v.duration * 100));
        let td = r.querySelector('td'), num = td ? td.textContent.trim() : '';
        if(!isNaN(tEnd) && tEnd > t){
          const pctEnd = Math.max(0, Math.min(100, tEnd / v.duration * 100));
          let w = Math.max(0.5, pctEnd - pct);   // floor so a short step's bar stays visible/clickable
          // The notch where the step's action landed, placed within the bar itself — `left` is a
          // fraction of the step's own span, so it stays put however wide the bar is drawn.
          let act = parseFloat(r.getAttribute('data-t-act'));
          let notch = '', actTip = '';
          if(!isNaN(act) && act > t && act <= tEnd){
            notch = `<span class="vmark-act" style="left:${((act - t) / (tEnd - t) * 100).toFixed(3)}%"></span>`;
            actTip = ` (acted ${fmtT(act)})`;
          }
          html += `<span class="vmark vmark-range" data-t="${t}" data-t-end="${tEnd}" style="left:${pct.toFixed(3)}%;width:${w.toFixed(3)}%">${notch}<span class="vmtip">Step ${esc(num)} · ${fmtT(t)}–${fmtT(tEnd)}${actTip}</span></span>`;
        } else {
          html += `<span class="vmark" data-t="${t}" style="left:${pct.toFixed(3)}%"><span class="vmtip">Step ${esc(num)} · ${fmtT(t)}</span></span>`;
        }
      });
      marks.innerHTML = html;
    }
    function meta(){ if(isFinite(v.duration)) seek.max = v.duration; clock(); ticks(); bands(); moveKnob(); if(scn) syncResultHeight(scn); }
    function toggle(){ if(v.paused) v.play(); else v.pause(); }
    btn.addEventListener('click', toggle);
    v.addEventListener('click', toggle);   // clicking the frame itself plays/pauses
    if(marks){
      // A range bar can span a meaningful chunk of the track, and it captures the pointer (it
      // needs to, to be clickable) — so without this, starting a drag from on top of one would
      // do nothing instead of scrubbing, unlike everywhere else on the bar. `pointerdown` here
      // takes over the drag ourselves: it tracks the pointer across the *whole* seekbar (the same
      // 7px inset `.vmarks`/`.vsegs`/`.vknobwrap` all share) until release, exactly like dragging
      // the native thumb would. A plain click (no movement) leaves `moved` false and falls
      // through to the precise per-mark seek below instead.
      let moved = false;
      function timeFromClientX(clientX){
        // `marks`' own box *is* the inset track (report.css gives .vmarks/.vsegs/.vknobwrap the
        // same left:7px;right:7px) — read that geometry instead of re-deriving it from the 7px
        // literal + .vseekwrap, which only happens to match today because the input is its sole
        // laid-out child.
        let rect = marks.getBoundingClientRect();
        const usable = Math.max(1, rect.width);
        let frac = Math.max(0, Math.min(1, (clientX - rect.left) / usable));
        return frac * v.duration;
      }
      function applyTime(t){
        v.currentTime = t;
        if(!seek.matches(':active')) seek.value = t;
        moveKnob();
        syncSiblings();
      }
      marks.addEventListener('pointerdown', (e) => {
        let m = e.target.closest('.vmark');
        if(!m || e.button !== 0 || !isFinite(v.duration) || v.duration <= 0) return;
        e.preventDefault();   // no text selection while dragging — focus is restored explicitly below
        // A mark sits on top of (and so intercepts clicks meant for) the native input beneath —
        // needed for it to be clickable/draggable at all — which also means that input never
        // gets focus this way, and arrow-key stepping after interacting with a mark would
        // otherwise be unreachable. Focus it ourselves to keep that native affordance working.
        seek.focus();
        moved = false;
        const startX = e.clientX;
        applyTime(timeFromClientX(e.clientX));
        function onMove(ev){
          if(Math.abs(ev.clientX - startX) > 2) moved = true;
          applyTime(timeFromClientX(ev.clientX));
        }
        // `pointerup` isn't guaranteed: the browser can take over a touch/pen gesture mid-drag
        // (this page scrolls, so a mostly-vertical one started on a mark ends in `pointercancel`
        // instead) and a mouse released outside the window drops it too. Either dangling listener
        // left `onMove` running forever, scrubbing on every later pointer move on the page.
        function onUp(){
          document.removeEventListener('pointermove', onMove);
          document.removeEventListener('pointerup', onUp);
          document.removeEventListener('pointercancel', onUp);
        }
        document.addEventListener('pointermove', onMove, {signal: SIGNAL});
        document.addEventListener('pointerup', onUp, {signal: SIGNAL});
        document.addEventListener('pointercancel', onUp, {signal: SIGNAL});
      });
      marks.addEventListener('click', (e) => {
        if(moved){ moved = false; return; }   // this click just ended a drag; already seeked
        // A point tick has one instant to seek to. A range bar has two — its exact start and end
        // — plus everything between, so a fixed-width hit zone at each edge (not a fraction of
        // the bar's own width, which would shrink to nothing on a short step) snaps a click there
        // to the exact boundary; a click elsewhere in the bar interpolates to the time under it,
        // rather than always snapping to the start regardless of where the bar itself was clicked.
        let m = e.target.closest('.vmark'); if(!m) return;
        let t = parseFloat(m.getAttribute('data-t')); if(isNaN(t)) return;
        let endAttr = m.getAttribute('data-t-end');
        let tEnd = endAttr !== null ? parseFloat(endAttr) : NaN;
        if(!isNaN(tEnd) && tEnd > t){
          let rect = m.getBoundingClientRect(), x = e.clientX - rect.left;
          const EDGE = Math.min(6, rect.width / 2);   // a sub-12px bar splits at its midpoint instead
          if(x <= EDGE){ /* exact start */ }
          else if(x >= rect.width - EDGE){ t = tEnd; }
          else{
            const span = Math.max(1, rect.width - 2 * EDGE);
            let frac = Math.max(0, Math.min(1, (x - EDGE) / span));
            t = t + frac * (tEnd - t);
          }
        }
        applyTime(t);
      });
    }
    v.addEventListener('play', paint);
    v.addEventListener('pause', paint);
    // BE-0428: play and seek propagate to every sibling recording in the same scenario, once, at
    // the moment they happen — never on every `timeupdate` tick. Two recordings are almost never
    // the same length (one target's steps often finish well before the other's), so pinning them
    // to march in lockstep the whole time would mean whichever is shorter keeps yanking the other
    // back to a clamped boundary for as long as it plays, and would then stop it outright at its
    // own end (see the `pause` handler below) — a sibling that starts in the right place is left to
    // play on at its own native rate after that, exactly like an ordinary unsynced video would.
    v.addEventListener('play', syncSiblings);
    v.addEventListener('pause', () => {
      // The shorter recording reaches `pause` via its own natural end (`v.ended`) before a longer
      // sibling does — that must not stop the sibling early. Only a real pause (the button, or the
      // frame click, both call `v.pause()` directly with `ended` still false) propagates.
      if(v.ended) return;
      syncSiblings();
    });
    v.addEventListener('seeked', syncSiblings);
    v.addEventListener('loadedmetadata', meta);
    v.addEventListener('timeupdate', () => {
      if(!seek.matches(':active')) seek.value = v.currentTime;   // don't fight an active drag
      clock();
      moveKnob();
    });
    seek.addEventListener('input', () => { v.currentTime = parseFloat(seek.value); moveKnob(); syncSiblings(); });
    paint(); meta();   // handle the case where metadata is already cached (event won't fire)
  });
  // Sync each scenario's recording with its step rows: click a step to seek there (or
  // click its screenshot to open the element viewer), and highlight the step whose time
  // window the playhead is in — scrolling it into view within the bounded steps list.
  function scrollIntoBox(box, row){
    if(!box || !row) return;
    const cr = box.getBoundingClientRect(), rr = row.getBoundingClientRect();
    if(cr.height <= 0) return;   // result view not visible (another tab is active)
    if(rr.top < cr.top) box.scrollTop -= (cr.top - rr.top) + 8;
    else if(rr.bottom > cr.bottom) box.scrollTop += (rr.bottom - cr.bottom) + 8;
  }
  // The instant a row takes over the highlight, and where a click on it seeks: the moment its
  // action went out (`data-t-act`), never before the step began (`data-t`). A step stamps its own
  // `data-t` before it screenshots, reads the tree and resolves its target — up to seconds before
  // the recording changes — so switching there ran the highlight ahead of the picture. No lead is
  // subtracted from the action: the screen answers a sent gesture a tenth or two of a second
  // later, so the action instant is already just ahead of the change it causes. A step that
  // recorded no action (`wait`, `assert`), or a run recorded before actions carried an instant,
  // switches at its start. Monotonic across a scenario's rows, because every step acts after it
  // starts and starts after the previous one ended.
  function rowSwitchTime(row){
    let t = parseFloat(row.getAttribute('data-t'));
    let a = parseFloat(row.getAttribute('data-t-act'));
    return isNaN(a) ? t : Math.max(t, a);
  }
  // The shared "which row is playing" rule: the last row (in array order) whose `rowSwitchTime` has
  // already passed, as of `currentTime`. Both the compact view's own sync (below) and the video
  // expand modal's clone (`vzBuildSteps`, above) use this same window on their own row set, so a
  // later change to it only has to land here once.
  function pickPlayingRow(rows, currentTime){
    let ct = currentTime + 0.001, cur = null;
    for(let i = 0; i < rows.length; i++){
      let t = rowSwitchTime(rows[i]);
      if(!isNaN(t) && t <= ct) cur = rows[i];
    }
    return cur;
  }
  // Calls `onTime` with `v`'s playhead once per display frame while it plays, and once on each
  // pause/seek/end. `timeupdate` alone fires only every quarter second or so, which left the
  // highlight trailing the change on screen. `requestVideoFrameCallback` would be the obvious
  // clock but is the wrong one here: every recorder writes a variable frame rate and stops
  // emitting frames while the screen is still, so it fires rarely during a static stretch and
  // reports the shown frame's own timestamp, which can be seconds behind the playhead. Reading
  // `currentTime` each animation frame tracks the playhead itself. `timeupdate` stays bound as the
  // paused-scrub path and as a safety net. Returns an unbind function, since the expand modal
  // rebinds its tracker on every mount.
  function trackPlayhead(v, onTime){
    let raf = 0;
    function cancel(){ if(raf) cancelAnimationFrame(raf); raf = 0; }
    function tick(){
      raf = 0;
      onTime(v.currentTime);
      if(!v.paused && !v.ended) raf = requestAnimationFrame(tick);
    }
    function onPlay(){ if(!raf) raf = requestAnimationFrame(tick); }
    function onStill(){ if(v.paused || v.ended) cancel(); onTime(v.currentTime); }
    const events = { play: onPlay, playing: onPlay, pause: onStill, ended: onStill, seeked: onStill, timeupdate: onStill };
    Object.keys(events).forEach((k) => { v.addEventListener(k, events[k]); });
    if(!v.paused && !v.ended) onPlay();
    return () => {
      cancel();
      Object.keys(events).forEach((k) => { v.removeEventListener(k, events[k]); });
    };
  }
  // A multi-target scenario's players each highlight their own step at once, so one shared tint
  // would leave two identical rows with no way to tell which recording each follows. Each player
  // takes a `lane-N` color (report.css) and hands it to its own rows — label, row tint, and the
  // row's target chip then all read as one pair. A single-player scenario stays unlaned and
  // keeps the plain default look.
  const LANES = 4;
  function assignLanes(scn){
    let players = [...scn.querySelectorAll('.player')].filter((q) => !isCam(q));
    if(players.length < 2) return;
    players.forEach((p, i) => {
      const lane = `lane-${i % LANES}`;
      let rows = rowsFor(scn, p.getAttribute('data-target') || '');
      p.classList.add(lane);
      rows.forEach((r) => { r.classList.add(lane); });
    });
  }
  ROOT.querySelectorAll('.scn').forEach((scn) => {
    assignLanes(scn);
    const box = scn.querySelector('.rich-scroll');
    // One pass per player rather than per scenario (BE-0428): each recording only ever seeks
    // itself and only ever highlights its own target's rows — a click on a web step never moves
    // the iOS recording's playhead, only (via `syncSiblings` above) follows it there. `rowsFor`
    // (above) is what ties a row to the one player it belongs to, including the primary's own,
    // whose player carries no target name of its own to match against.
    scn.querySelectorAll('.player').forEach((p, playerIndex) => {
      let v = p.querySelector('video'); if(!v || isCam(p)) return;
      let target = p.getAttribute('data-target') || '';
      let rows = rowsFor(scn, target);
      if(!rows.length) return;
      let lastCur = null, head = null;
      // One class per player: two recordings may sit inside the same folded group.
      const headClass = `playing-p${playerIndex}`;
      function markFoldedHead(){
        const next = lastCur && lastCur.hidden
          ? lastCur.closest('tbody').querySelector(`tr.grouphead[data-group-id="${lastCur.getAttribute('data-group-id')}"]`)
          : null;
        if(head) head.classList.remove(headClass);
        head = next;
        if(head) head.classList.add(headClass);
      }
      // Folding or unfolding while paused moves no playhead; the fold handlers above have already
      // run by the time this one does.
      ROOT.addEventListener('click', (e) => {
        if(!e.target.closest('.grouptoggle, [data-act]')) return;
        const wasFolded = head;
        markFoldedHead();
        // Only a fold that reveals the playing row scrolls; other toggles leave the box alone.
        if(wasFolded && !head) scrollIntoBox(box, lastCur);
      });
      rows.forEach((r) => {
        r.addEventListener('click', (e) => {
          // links / tree button / screenshot / the step's own jump buttons handled elsewhere
          // (a jump button seeks to its own instant instead of the row's default start).
          if(e.target.closest('a') || e.target.closest('.treebtn') || e.target.closest('.shot') || e.target.closest('.stepjump')) return;
          // Seek to the step's action, not to its start: from there the row the viewer clicked is
          // the one lit, and what it did appears a moment later. The row's own start stays one
          // click away on its `.stepjump` button. Seek only: keep playing if
          // already playing, stay paused if paused.
          let t = rowSwitchTime(r);
          if(!isNaN(t)){ v.currentTime = t; }
        });
        // A step's own start/end jump buttons (its `before`/`after` moment) — stop the click from
        // also firing the row handler above, which would otherwise re-seek to the row's start right
        // after the end button just seeked past it. Scoped to this player's own rows, same as the
        // row click above: a jump button always belongs to the row it is drawn inside of.
        r.querySelectorAll('.stepjump').forEach((btn) => {
          btn.addEventListener('click', (e) => {
            e.stopPropagation();
            let t = parseFloat(btn.getAttribute('data-t'));
            if(!isNaN(t)){ v.currentTime = t; }
          });
        });
      });
      trackPlayhead(v, (t) => {
        let cur = pickPlayingRow(rows, t);
        if(cur === lastCur) return;
        rows.forEach((r) => { r.classList.toggle('playing', r===cur); });
        lastCur = cur;
        markFoldedHead();
        // A hidden row measures as all zeros, which would read as above the box and scroll away.
        if(cur && !cur.hidden) scrollIntoBox(box, cur);
      });
    });
  });
})();
