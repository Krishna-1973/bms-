/* The report screen: energy report, BMS manual and points list in; executive report and detailed gap analysis out.
   It calls /api/v1 on the same origin. Plain script, no build step. */
(function () {
  'use strict';

  const API = '/api/v1';
  const KEY_STORE = 'bvd.connectionKey'; // the same key the full workspace keeps
  const BASIS = 'AIRAH';
  const CUR_STORE = 'bvd.currency'; // the last currency chosen on this computer
  // localStorage (not sessionStorage): closing the Edge/Chrome app window ends the session and
  // was making every reopen look like a fresh install even though reports stay in the SQLite DB.
  const LAST_BID_STORE = 'bvd.lastBuildingId';
  const CURRENCIES = ['A$|en-AU', '£|en-GB', '₹|en-IN'];
  const POLL_MS = 2000;
  const ANALYSIS_TIMEOUT_MS = 15 * 60 * 1000;
  const REPORT_TIMEOUT_MS = 30 * 60 * 1000; // rendering with the AI narrative can take 10 minutes or more

  const $ = id => document.getElementById(id);
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  let connectionKey = '';
  try { connectionKey = localStorage.getItem(KEY_STORE) || ''; } catch (e) { /* storage blocked: asked again on reload */ }

  let sse = null;
  let sseConnected = false;
  let currentBuildingId = null;
  let lastRun = null; // { bid, pid, runId, ai } of the reports on screen, to render them again with the AI findings
  let aiLive = { reachable: false, chat_available: false, chat_model: null, active_jobs: 0 };
  const eventListeners = new Set();

  function updateLiveBar() {
    const dot = $('liveDot');
    const txt = $('liveText');
    if (!dot || !txt) return;
    if (!sseConnected) {
      dot.className = 'dot bad';
      txt.textContent = 'Reconnecting…';
      return;
    }
    dot.className = 'dot ok';
    const aiTxt = aiLive.chat_available
      ? `AI: ${aiLive.chat_model}`
      : (aiLive.reachable ? 'AI: no chat model' : 'AI: offline');
    const jobsTxt = aiLive.active_jobs > 0 ? ` · ${aiLive.active_jobs} running` : '';
    txt.textContent = `Live · ${aiTxt}${jobsTxt}`;
  }

  function connectEvents() {
    if (sse) { try { sse.close(); } catch (e) {} sse = null; }
    const query = connectionKey ? { api_key: connectionKey } : undefined;
    sse = new EventSource(url('/events/stream', query));
    sse.onopen = () => { sseConnected = true; updateLiveBar(); };
    sse.onerror = () => { sseConnected = false; updateLiveBar(); };
    const dispatch = (type, raw) => {
      let data = {};
      try { data = JSON.parse(raw); } catch (e) { return; }
      if (type === 'system.status') {
        aiLive.reachable = !!data.ai_reachable;
        aiLive.chat_available = !!data.chat_available;
        aiLive.chat_model = data.chat_model || null;
        aiLive.active_jobs = Array.isArray(data.active_jobs) ? data.active_jobs.length : 0;
        updateLiveBar();
      } else if (type === 'system.jobs') {
        aiLive.active_jobs = Number(data.active || 0);
        updateLiveBar();
      } else if (type === 'enrichment.progress' && currentBuildingId && data.building_id === currentBuildingId) {
        updateEnrichmentBar(data);
      }
      eventListeners.forEach(fn => { try { fn(type, data); } catch (e) {} });
    };
    ['system.status', 'system.jobs', 'document.indexed', 'analysis.progress', 'enrichment.progress', 'report.progress']
      .forEach(t => sse.addEventListener(t, e => dispatch(t, e.data)));
  }

  function onEvent(fn) {
    eventListeners.add(fn);
    return () => eventListeners.delete(fn);
  }

  function updateEnrichmentBar(d) {
    const bar = $('enrichBar');
    if (!bar) return;
    bar.hidden = false;
    const total = Number(d.targets || 0);
    const done = Number(d.done || 0);
    const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : (d.status === 'done' ? 100 : 0);
    $('enrichFill').style.width = `${pct}%`;
    const findings = Number(d.findings || 0);
    // the reports on screen were rendered before the AI findings existed: offer to render them again with the findings
    const finished = ['done', 'partial'].includes(d.status);
    $('enrichUpdate').hidden = !(finished && findings > 0 && lastRun && d.run_id === lastRun.runId);
    if (d.status === 'done') {
      $('enrichLabel').textContent = 'AI findings complete';
      $('enrichStat').textContent = `${findings} finding(s) from ${total} strategies`;
    } else if (d.status === 'partial' || d.status === 'failed') {
      $('enrichLabel').textContent = `AI findings ${d.status}`;
      $('enrichStat').textContent = `${done}/${total} strategies · ${findings} finding(s)`;
    } else {
      $('enrichLabel').textContent = `AI findings enrichment (${d.model || 'local AI'})`;
      $('enrichStat').textContent = `${done}/${total} strategies · ${findings} finding(s)${d.target ? ` · ${d.target}` : ''}`;
    }
  }

  class ApiError extends Error {
    constructor(message, status, code) {
      super(message);
      this.status = status;
      this.code = code;
    }
  }

  // ---------------------------------------------------------------- API

  function url(path, query) {
    const q = query ? Object.entries(query).filter(([, v]) => v !== undefined && v !== null && v !== '') : [];
    return API + path + (q.length ? '?' + new URLSearchParams(q).toString() : '');
  }

  async function errorFrom(res) {
    let body = null;
    try { body = await res.json(); } catch (e) { /* not JSON */ }
    const err = body && body.error;
    return new ApiError((err && err.message) || `Request failed (${res.status})`, res.status, err ? err.code : 'error');
  }

  let runBusy = false;
  window.addEventListener('beforeunload', (e) => {
    if (!runBusy) return;
    e.preventDefault();
    e.returnValue = '';
  });

  // raw: return the response itself (for file downloads)
  async function call(path, opts = {}, retry = true) {
    const { method = 'GET', json, form, query, raw = false } = opts;
    const headers = { Accept: 'application/json' };
    if (connectionKey) headers['X-API-Key'] = connectionKey;
    const init = { method, headers };
    if (json !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(json);
    }
    if (form) init.body = form;

    let res;
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        res = await fetch(url(path, query), init);
        break;
      } catch (e) {
        if (attempt < 3) await sleep(500 * (attempt + 1));
      }
    }
    if (!res) {
      throw new ApiError('Cannot reach Building Value Discovery. Check that it is running on this computer.', 0, 'network');
    }
    if (res.status === 401 && retry && await askForKey()) return call(path, opts, false);
    if (!res.ok) throw await errorFrom(res);
    if (raw) return res;
    if (res.status === 204) return null;
    return res.json();
  }

  // Polls check() until it returns { done: true, value }. check() may throw to stop.
  // onTick(seconds) is called after each unfinished check, so the step can show how long it has been running.
  async function poll(check, what, limitMs, onTick) {
    const started = Date.now();
    let netFails = 0;
    for (;;) {
      try {
        const r = await check();
        netFails = 0;
        if (r.done) return r.value;
      } catch (e) {
        // Tolerate brief network blips during long runs; hard errors still stop the poll.
        if (e && e.code === 'network' && netFails < 8) {
          netFails += 1;
        } else {
          throw e;
        }
      }
      const secs = Math.round((Date.now() - started) / 1000);
      if (Date.now() - started > limitMs) {
        throw new ApiError(`${what} is still not finished after ${Math.round(limitMs / 60000)} minutes. Keep this page open and try again, or check the server log.`, 0, 'timeout');
      }
      if (onTick) onTick(secs);
      await sleep(POLL_MS);
    }
  }

  function waitReportRealtime(id, onStage) {
    return new Promise((resolve, reject) => {
      let settled = false;
      let fallbackTimer = null;
      const deadline = setTimeout(() => {
        if (!settled) {
          finish();
          reject(new ApiError('A report is still not finished after 30 minutes.', 0, 'timeout'));
        }
      }, REPORT_TIMEOUT_MS);

      const finish = () => {
        settled = true;
        unsub();
        clearTimeout(deadline);
        if (fallbackTimer) clearInterval(fallbackTimer);
      };

      const checkNow = async () => {
        try {
          const r = await call(`/reports/${id}`);
          if (r.status === 'ready' || r.status === 'failed') {
            if (!settled) { finish(); resolve(r); }
          }
        } catch (e) {
          // Keep waiting on brief network errors; only fail the report wait for hard API errors.
          if (e && e.code === 'network') return;
          if (!settled) { finish(); reject(e); }
        }
      };

      const unsub = onEvent((type, d) => {
        if (type !== 'report.progress' || d.report_id !== id) return;
        if (onStage) onStage(d);
        if (d.status === 'ready' || d.status === 'failed') {
          checkNow();
        }
      });

      // Initial check in case it already finished before subscription, plus gentle reconciliation check
      checkNow();
      fallbackTimer = setInterval(checkNow, 5000);
    });
  }

  // ---------------------------------------------------------------- access key

  let keyPending = null;
  let keyResolve = null;

  function askForKey() {
    if (!keyPending) {
      keyPending = new Promise(resolve => {
        keyResolve = resolve;
        $('keyIn').value = '';
        $('keyErr').hidden = true;
        $('keyDlg').showModal();
        $('keyIn').focus();
      });
    }
    return keyPending;
  }

  function settleKey(ok) {
    const done = keyResolve;
    keyPending = null;
    keyResolve = null;
    if (done) done(ok);
  }

  async function connectWithKey() {
    const key = $('keyIn').value.trim();
    if (!key) return;
    $('keyOk').disabled = true;
    let ok = false;
    try {
      const res = await fetch(url('/auth/me'), { headers: { Accept: 'application/json', 'X-API-Key': key } });
      ok = res.ok && (await res.json()).authenticated === true;
    } catch (e) { ok = false; }
    $('keyOk').disabled = false;
    if (!ok) {
      $('keyErr').textContent = 'The server did not accept this key.';
      $('keyErr').hidden = false;
      return;
    }
    connectionKey = key;
    try { localStorage.setItem(KEY_STORE, key); } catch (e) { /* kept for this page only */ }
    $('keyDlg').close();
    connectEvents();
    settleKey(true);
  }

  function cancelKey() {
    if ($('keyDlg').open) $('keyDlg').close();
    settleKey(false);
  }

  // Asks at the start when the server needs a key, so the user is not surprised by it halfway through.
  async function checkAccess() {
    try {
      const headers = connectionKey ? { 'X-API-Key': connectionKey } : {};
      const me = await (await fetch(url('/auth/me'), { headers })).json();
      if (me.auth_required && !me.authenticated) await askForKey();
    } catch (e) { /* the form still works; errors show when the user runs it */ }
  }

  // ---------------------------------------------------------------- small helpers

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };

  function banner(msg) {
    const b = $('banner');
    b.textContent = msg || '';
    b.hidden = !msg;
    if (msg) b.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  // The inputs rail (#form) stays on screen; the board on the right shows idle, progress or reports.
  function show(id) {
    const board = id === 'form' ? 'idle' : id;
    ['idle', 'progress', 'reports'].forEach(s => { $(s).hidden = s !== board; });
    $('form').inert = id === 'progress';
    if (id !== 'form' && window.matchMedia('(max-width: 980px)').matches) {
      $('board').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  // Theme: auto (follows the system), light or dark. Remembered in this browser.
  const THEME_STORE = 'bvd.theme';
  function wireTheme() {
    const order = ['auto', 'light', 'dark'];
    const apply = t => {
      if (t === 'auto') delete document.documentElement.dataset.theme;
      else document.documentElement.dataset.theme = t;
      $('themeBtn').textContent = `Theme: ${t}`;
    };
    let cur = 'auto';
    try { const saved = localStorage.getItem(THEME_STORE); if (order.includes(saved)) cur = saved; } catch (e) { /* storage blocked */ }
    apply(cur);
    $('themeBtn').addEventListener('click', () => {
      cur = order[(order.indexOf(cur) + 1) % order.length];
      apply(cur);
      try { localStorage.setItem(THEME_STORE, cur); } catch (e) { /* not remembered */ }
    });
  }

  function setStage(n) {
    document.querySelectorAll('.step').forEach(s => {
      const i = Number(s.dataset.step);
      s.classList.toggle('active', i === n);
      s.classList.toggle('done', i < n);
    });
  }

  function files(id) { return Array.from($(id).files || []); }

  // '' -> null (not given); a number >= 0 -> the number; anything else -> NaN
  function numberOf(id) {
    const v = $(id).value.trim();
    if (v === '') return null;
    const n = Number(v);
    return Number.isFinite(n) && n >= 0 ? n : NaN;
  }

  // Twelve equal months ending last month, for an annual kWh with no monthly bills.
  function monthlyCsv(kwh) {
    const now = new Date();
    const perMonth = Math.round(kwh / 12);
    const rows = ['Month,kWh'];
    for (let i = 12; i >= 1; i--) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
      rows.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')},${perMonth}`);
    }
    return rows.join('\n');
  }

  function fileNameFrom(res) {
    const cd = res.headers.get('Content-Disposition') || '';
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    if (!m) return '';
    try { return decodeURIComponent(m[1]); } catch (e) { return m[1]; }
  }

  function saveBlob(blob, name) {
    const u = URL.createObjectURL(blob);
    const a = el('a');
    a.href = u;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 4000);
  }

  // ---------------------------------------------------------------- upload boxes

  function accepts(input, file) {
    const name = file.name.toLowerCase();
    return input.accept.split(',').map(s => s.trim().toLowerCase()).some(ext => name.endsWith(ext));
  }

  function wireBox(inputId, pickedId) {
    const input = $(inputId);
    const box = input.closest('.cat');
    const show = () => {
      const names = Array.from(input.files).map(f => f.name);
      $(pickedId).textContent = names.length ? names.join(', ') : 'No file chosen';
    };
    input.addEventListener('change', show);
    box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('over'); });
    box.addEventListener('dragleave', () => box.classList.remove('over'));
    box.addEventListener('drop', e => {
      e.preventDefault();
      box.classList.remove('over');
      const dropped = Array.from(e.dataTransfer.files);
      const ok = dropped.filter(f => accepts(input, f));
      if (!ok.length) {
        banner(`That file is not accepted here. This box takes ${input.accept.replace(/\./g, '').replace(/,/g, ', ').toUpperCase()}.`);
        return;
      }
      const dt = new DataTransfer();
      const keep = input.multiple ? Array.from(input.files).concat(ok) : ok.slice(0, 1);
      keep.forEach(f => dt.items.add(f));
      input.files = dt.files;
      input.dispatchEvent(new Event('change')); // updates the picked-file label and reads the site settings
      if (dropped.length > ok.length) banner(`${dropped.length - ok.length} file(s) skipped: this box takes ${input.accept}.`);
    });
  }

  // ---------------------------------------------------------------- site settings from the BMS manual

  // A field counts as the user's own only when they typed in it. Values filled in from the manual are not sent as
  // overrides: the server reads them from the manual itself, so the report records where each value came from.
  const SITE_FIELDS = ['fName', 'fKwh', 'fRate', 'fArea'];
  const SITE_LABEL = { fName: 'building name', fKwh: 'annual kWh', fRate: 'energy rate', fArea: 'floor area' };
  const MANUAL_KEY = { fName: 'name', fKwh: 'annual_kwh', fRate: 'rate', fArea: 'area' };
  let sitePreviewSeq = 0;

  function edited(id) { return $(id).dataset.edited === '1' && $(id).value.trim() !== ''; }

  function setSiteHint(id, text, tone) {
    const input = $(id);
    let hint = input.parentElement.querySelector('.site-hint');
    if (!text) { if (hint) hint.remove(); return; }
    if (!hint) {
      hint = el('small', 'site-hint');
      input.parentElement.append(hint);
    }
    hint.textContent = text;
    hint.style.color = tone === 'warn' ? 'var(--warn)' : '';
  }

  function resetSiteFromManual() {
    sitePreviewSeq++;
    SITE_FIELDS.forEach(id => {
      const input = $(id);
      if (input.dataset.edited !== '1') input.value = '';
      input.placeholder = id === 'fKwh' ? 'from bills or the manual' : 'from the BMS manual';
      setSiteHint(id, '');
    });
    $('siteFound').hidden = true;
  }

  async function readSiteFromManual() {
    const manual = files('fManual');
    if (!manual.length) { resetSiteFromManual(); return; }
    const seq = ++sitePreviewSeq;
    const found = $('siteFound');
    found.hidden = false;
    found.textContent = 'Reading the BMS manual…';
    try {
      const fd = new FormData();
      fd.append('file', manual[0], manual[0].name);
      const r = await call('/manuals/site-preview', { method: 'POST', form: fd });
      if (seq !== sitePreviewSeq) return; // a newer file was chosen meanwhile
      const got = [];
      SITE_FIELDS.forEach(id => {
        const input = $(id);
        const f = r.site[MANUAL_KEY[id]];
        if (!f) {
          input.placeholder = id === 'fKwh' ? 'from the energy report' : 'not in the manual: enter it';
          if (input.dataset.edited !== '1') input.value = '';
          setSiteHint(id, id === 'fKwh' ? '' : 'Not stated in the manual.', 'warn');
          return;
        }
        if (input.dataset.edited !== '1') input.value = f.value;
        const where = f.page ? `page ${f.page}` : 'the manual';
        setSiteHint(id, `From the manual (${where}${f.confidence && f.confidence !== 'stated' ? `, ${f.confidence}` : ''}).`);
        got.push(SITE_LABEL[id]);
      });
      const missing = SITE_FIELDS.filter(id => !r.site[MANUAL_KEY[id]] && id !== 'fKwh').map(id => SITE_LABEL[id]);
      found.textContent = (got.length ? `Read from ${r.filename}: ${got.join(', ')}.` : `${r.filename} does not state any of these settings.`)
        + (missing.length ? ` Not in the manual: ${missing.join(', ')}. Enter ${missing.length > 1 ? 'them' : 'it'} below, or the report will use assumed defaults.` : '');
    } catch (e) {
      if (seq !== sitePreviewSeq) return;
      found.textContent = `Could not read site settings from the manual: ${e.message} They are read again when the report is generated.`;
    }
  }

  function wireSiteFields() {
    SITE_FIELDS.forEach(id => {
      $(id).addEventListener('input', () => {
        $(id).dataset.edited = '1';
        setSiteHint(id, $(id).value.trim() === '' ? '' : 'Entered by you. This overrides the manual.');
        if ($(id).value.trim() === '') { delete $(id).dataset.edited; readSiteFromManual(); }
      });
    });
    $('fManual').addEventListener('change', readSiteFromManual);
  }

  // ---------------------------------------------------------------- progress list

  // Adds one line to the progress list and runs fn(s) under it. s.note() sets the text, s.skip() marks it skipped.
  async function step(label, fn) {
    const li = el('li', 'run');
    li.append(el('span', 'mark'), el('span', 'lbl', label), el('span', 'note'));
    $('steps').append(li);
    const set = (cls, text) => {
      li.className = cls;
      if (text !== undefined) li.querySelector('.note').textContent = text;
    };
    const s = { note: t => set(li.className, t), skip: t => set('skip', t) };
    try {
      const value = await fn(s);
      if (li.className === 'run') set('ok');
      return value;
    } catch (e) {
      set('fail', e.message);
      throw e;
    }
  }

  // ---------------------------------------------------------------- the run

  async function generate() {
    banner('');
    // Only what the user typed is an override. Everything else is read from the BMS manual (or the energy report) by
    // the server, so the report can say where each value came from.
    runBusy = true;
    const name = $('fName').value.trim() || 'My Building';
    const nameOverride = edited('fName') ? name : null;
    const kwh = edited('fKwh') ? numberOf('fKwh') : null;
    const rate = edited('fRate') ? numberOf('fRate') : null;
    const area = edited('fArea') ? numberOf('fArea') : null;
    const bad = [['fKwh', kwh, 'Annual kWh'], ['fRate', rate, 'Energy rate'], ['fArea', area, 'Floor area']]
      .find(([id, v]) => Number.isNaN(v) || (edited(id) && v === null));
    if (bad) { banner(`${bad[2]} must be a number of zero or more.`); return; }

    // Ask for the tariff: without it the reports cannot show spend, savings, NPV or payback (they say TARIFF NEEDED)
    if ($('fRate').value.trim() === '') {
      const cur = currencySymbol();
      const go = window.confirm(`No energy rate entered.\n\nEnter the electricity tariff in ${cur}/kWh so both reports `
        + `show spend, savings, NPV and payback in ${cur}.\n\nCancel = enter the rate now.\n`
        + 'OK = continue without money values (the reports will say TARIFF NEEDED).');
      if (!go) {
        banner(`Enter the energy rate in ${cur}/kWh, then press Generate both reports.`);
        $('fRate').focus();
        return;
      }
    }

    const energy = files('fEnergy');
    const manual = files('fManual');
    const points = files('fPoints');

    $('go').disabled = true;
    $('back').hidden = true;
    $('steps').textContent = '';
    show('progress');
    setStage(2);

    try {
      const b = await step('Creating the building', async s => {
        s.note(name);
        return call('/buildings', { method: 'POST', json: { name, basis: BASIS } });
      });
      const bid = b.id;
      const pid = b.default_project_id;
      currentBuildingId = bid;
      $('enrichBar').hidden = true;
      $('chatLog').textContent = '';

      await step('Energy report', async s => {
        if (energy.length) {
          if (kwh !== null) s.note('Annual kWh ignored: the energy report was uploaded');
          const fd = new FormData();
          energy.forEach(f => fd.append('files', f, f.name));
          await call(`/buildings/${bid}/bills/electricity`, { method: 'POST', form: fd });
          s.note(`${energy.length} file(s) read`);
        } else if (kwh !== null) {
          await call(`/buildings/${bid}/bills/electricity`, { method: 'PUT', json: { text: monthlyCsv(kwh) } });
          s.note('Annual kWh spread evenly over 12 months (no monthly bills uploaded)');
        } else {
          s.skip('None given: the energy figures come from the BMS manual, if it states them');
        }
      });

      const manualRes = await step('BMS manual', async s => {
        if (!manual.length) return s.skip('Not provided');
        const fd = new FormData();
        fd.append('file', manual[0], manual[0].name);
        s.note(manual[0].name);
        return call(`/buildings/${bid}/manuals`, { method: 'POST', form: fd });
      });
      const manualDocId = manualRes && manualRes.documents && manualRes.documents[0] ? manualRes.documents[0].id
        : (manualRes && manualRes.duplicates && manualRes.duplicates[0]) || null;
      $('manualFacts').hidden = true;

      await step('Qwen reads the manual', async s => {
        if (!manualDocId) return s.skip('No manual');
        if (!($('fAiManual') && $('fAiManual').checked)) {
          s.skip('Not waiting: the AI keeps reading in the background and the facts appear under the reports');
          return null;
        }
        if (!aiLive.chat_available) return s.skip('The local AI is not available, so only the built-in reader was used');
        const ai = await waitManualReading(manualDocId, s);
        if (ai && ai.timedOut) s.skip('Still reading: the facts appear under the reports when it finishes');
        else if (ai && (ai.status === 'unavailable' || ai.status === 'skipped')) s.skip(ai.reason || 'The AI could not read this manual');
        else if (ai) s.note(`${ai.facts_found ?? 0} fact(s) found${ai.dropped && ai.dropped.length ? `, ${ai.dropped.length} dropped (not supported by the text)` : ''}`);
        return ai;
      });

      // After the manual: reading a manual refills every setting it does not find, so values typed here are saved last.
      await step('Site settings', async s => {
        const profile = { currency: currencyCode() };
        if (nameOverride !== null) profile.name = nameOverride;
        if (rate !== null) profile.rate = rate;
        if (area !== null) profile.area = area;
        await call(`/buildings/${bid}/profile`, { method: 'PUT', json: profile });
        const typed = [nameOverride !== null && 'name', rate !== null && 'rate', area !== null && 'floor area']
          .filter(Boolean);
        s.note(manual.length
          ? (typed.length ? `Read from the manual; you entered: ${typed.join(', ')}` : 'Read from the manual')
          : (typed.length ? `Entered: ${typed.join(', ')}` : 'No manual: defaults used where nothing was entered'));
      });

      await step('AIRAH + ASHRAE G36 matrices', async s => {
        // Must succeed — otherwise Sensor stays 0/82 and overall ~25.
        const d = await call(`/buildings/${bid}/points/import-defaults`, { method: 'POST' });
        const mapped = d.mapped != null ? d.mapped : null;
        if (mapped != null && mapped < 10) {
          throw new ApiError(
            `Point mapping failed (${mapped} mapped). Re-install the app or upload a filled BMS_Points.xlsx.`,
            0, 'points_not_mapped');
        }
        s.note(mapped != null
          ? `Defaults loaded · ${mapped} points mapped` + (d.verified != null ? ` · ${d.verified} verified` : '')
          : `Loaded ${(d.imported || []).length} default matrix file(s)`);

        if (!points.length) return d;
        // Empty AIRAH "specs" templates (0 site refs) must never replace the filled defaults —
        // that is what made shared laptops show overall ~25 / Sensor 0.
        const overrideName = points[0].name || '';
        if (/specs/i.test(overrideName) || /traceability_matrix_airah(?!_site)/i.test(overrideName)) {
          s.skip(`Ignored ${overrideName}: that file is an empty template. Built-in defaults kept.`);
          return d;
        }
        const fd = new FormData();
        fd.append('file', points[0], overrideName);
        try {
          const r = await call(`/buildings/${bid}/points/import`, {
            method: 'POST', form: fd, query: { frameworks: 'airah,ashrae-g36' },
          });
          const map = await call(`/buildings/${bid}/mappings`, { query: { framework: 'airah' } });
          const after = (map.counts?.mapped || 0) + (map.counts?.verified || 0);
          if (after < 10) {
            throw new ApiError(
              `Override left only ${after} points mapped. Clear the BMS points slot and generate again (defaults are enough).`,
              0, 'points_not_mapped');
          }
          const matrixMsg = (r.messages || []).find(m => /traceability matrix/i.test(m));
          if (matrixMsg) s.note(`Override: ${matrixMsg} · ${after} mapped`);
          else s.note(`Override: ${r.created ?? 0} points imported · ${after} mapped`);
          return r;
        } catch (e) {
          if (e && e.code === 'points_not_mapped') throw e;
          s.skip(`Override not imported (defaults kept): ${e.message}`);
          return d;
        }
      });

      const run = await step('Analysing (AIRAH DA28)', async s => {
        const accepted = await call(`/buildings/${bid}/analysis/airah`, {
          method: 'POST',
          query: { async: 'true' },
          json: { project_id: pid, tz_offset_minutes: new Date().getTimezoneOffset() },
        });
        const result = await poll(async () => {
          const r = await call(`/analysis/${accepted.run_id}`);
          if (r.status === 'succeeded') return { done: true, value: r };
          if (r.status === 'failed') throw new ApiError(r.error || 'The analysis failed.', 0, 'analysis_failed');
          return { done: false };
        }, 'The analysis', ANALYSIS_TIMEOUT_MS, secs => s.note(`running for ${secs} s`));
        if (result.overall != null) s.note(`Overall score ${result.overall}`);
        return result;
      });

      const wantAiNarrative = !!($('fAiNarrative') && $('fAiNarrative').checked);
      lastRun = { bid, pid, runId: run.id, ai: wantAiNarrative };
      const pair = await step('Writing both reports', async () => call(`/buildings/${bid}/reports/pair`, {
        method: 'POST',
        query: { async: 'true' },
        json: { framework: 'airah', project_id: pid, run_id: run.id, formats: ['html', 'pdf'], ai_summary: wantAiNarrative },
      }));

      const reports = await step('Rendering the reports', async s => {
        const started = Date.now();
        const stages = { executive: 'Queued', detailed_gap: 'Queued' };
        const updateNote = () => {
          const secs = Math.round((Date.now() - started) / 1000);
          s.note(`Executive: ${stages.executive} · Detailed: ${stages.detailed_gap} (${secs} s)`);
        };
        updateNote();
        const timer = setInterval(updateNote, 1000);
        try {
          const [executive, detailed] = await Promise.all([
            waitReportRealtime(pair.executive.id, d => { stages.executive = d.message || d.stage || d.status; updateNote(); }),
            waitReportRealtime(pair.detailed_gap.id, d => { stages.detailed_gap = d.message || d.stage || d.status; updateNote(); }),
          ]);
          s.note(`Done in ${Math.round((Date.now() - started) / 1000)} s`);
          return { executive, detailed };
        } finally {
          clearInterval(timer);
        }
      });

      setStage(3);
      try { localStorage.setItem(LAST_BID_STORE, bid); } catch (e) { /* ignore */ }
      // Always show the highest version for each kind (avoids Preview opening an older v1 after a re-run).
      await showLatestReports(bid, { executive: reports.executive, detailed: reports.detailed, ai: wantAiNarrative });
      $('chatBox').hidden = !aiLive.chat_available;
      show('reports');
      if (manualDocId) watchManualFacts(bid, manualDocId);
    } catch (e) {
      banner(e.message || 'Something went wrong.');
      $('back').hidden = false;
    } finally {
      runBusy = false;
      $('go').disabled = false;
    }
  }

  // ---------------------------------------------------------------- manual read by the local AI

  const MANUAL_AI_TIMEOUT_MS = 20 * 60 * 1000; // a 4B model on a laptop reads a long manual slowly

  // Waits until Qwen has finished the facts of one manual. Returns its ai_extraction record (timedOut: true if it ran out of time).
  async function waitManualReading(docId, s) {
    let what = 'Waiting for the AI queue';
    try {
      return await poll(async () => {
        const st = await call(`/documents/${docId}/status`);
        const ai = st.ai_extraction;
        if (st.status === 'failed') return { done: true, value: { status: 'skipped', reason: st.error || 'The document could not be read' } };
        if (ai && ai.facts_done) return { done: true, value: ai };
        if (ai) what = `${ai.step || 'Reading'}${ai.total ? ` (${ai.done ?? 0}/${ai.total} parts)` : ''}`;
        return { done: false };
      }, 'Reading the manual', MANUAL_AI_TIMEOUT_MS, secs => {
        s.note(`${what} · ${Math.floor(secs / 60)} min ${secs % 60} s`);
      });
    } catch (e) {
      if (e.code === 'timeout') return { timedOut: true };
      throw e;
    }
  }

  const FACT_LABELS = {
    address: 'Address', building_type: 'Building type', floors: 'Floors', occupancy: 'Occupancy',
    floor_area: 'Floor area', operating_hours: 'Operating hours', energy_sources: 'Energy sources',
    hvac_system_types: 'HVAC plant', bms_platform: 'BMS platform', control_systems: 'Control systems',
  };

  async function showManualFacts(bid, docId) {
    const rows = (await call(`/buildings/${bid}/extracted-data`))
      .filter(r => r.document_id === docId && String(r.method).startsWith('ai:'));
    const box = $('manualFacts');
    const list = $('manualFactsList');
    list.textContent = '';
    let note = '';
    try {
      const st = await call(`/documents/${docId}/status`);
      const ai = st.ai_extraction || {};
      if (ai.status === 'unavailable') note = `The local AI was not available: ${ai.reason || 'no reason given'}.`;
      else if (!ai.facts_done) note = 'Qwen is still reading the manual. This list fills in when it finishes.';
      else if (!rows.length) note = 'Qwen did not find any additional facts that the manual quotes.';
      else note = `Read by ${ai.model || 'the local AI'}. Each one quotes the manual and is unverified: it is not used in the scores until you confirm it.`;
      if (ai.dropped && ai.dropped.length) note += ` ${ai.dropped.length} answer(s) were dropped because the text did not support them.`;
    } catch (e) { /* the list alone is still useful */ }
    $('manualFactsNote').textContent = note;
    rows.forEach(r => {
      const row = document.createElement('div');
      row.className = 'fact-row';
      const label = document.createElement('b');
      label.textContent = FACT_LABELS[r.field] || r.field;
      const val = document.createElement('span');
      val.textContent = r.value;
      const tag = document.createElement('span');
      tag.className = 'fact-tag';
      tag.textContent = `${r.page ? `page ${r.page} · ` : ''}${r.verification_status}`;
      row.append(label, val, tag);
      if (r.quote) {
        const q = document.createElement('blockquote');
        q.textContent = `“${r.quote}”`;
        row.append(q);
      }
      list.append(row);
    });
    box.hidden = !(rows.length || note);
    return rows.length;
  }

  // After the reports are shown: keep the panel in step with Qwen until it has finished the facts.
  async function watchManualFacts(bid, docId) {
    const started = Date.now();
    for (;;) {
      if (currentBuildingId !== bid) return; // the user started another building
      try {
        await showManualFacts(bid, docId);
        const ai = (await call(`/documents/${docId}/status`)).ai_extraction;
        if (ai && ai.facts_done) return;
        if (!aiLive.chat_available && !ai) return;
      } catch (e) { return; }
      if (Date.now() - started > MANUAL_AI_TIMEOUT_MS) return;
      await sleep(5000);
    }
  }

  // ---------------------------------------------------------------- reports

  let previewUrl = null;

  function closePreview() {
    const dlg = $('previewDlg');
    if (dlg.open) dlg.close();
    $('previewFrame').src = 'about:blank';
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }
  }

  async function preview(r, title) {
    const res = await call(`/reports/${r.id}/download`, { query: { format: 'html' }, raw: true });
    const blob = new Blob([await res.blob()], { type: 'text/html' });
    closePreview();
    previewUrl = URL.createObjectURL(blob);
    $('previewTitle').textContent = title;
    $('previewFrame').src = previewUrl;
    $('previewDlg').showModal();
  }

  async function download(r, format, title) {
    const res = await call(`/reports/${r.id}/download`, { query: { format }, raw: true });
    saveBlob(await res.blob(), fileNameFrom(res) || `${title}.${format}`);
  }

  function button(label, onClick, kind = '') {
    const b = el('button', `btn small ${kind}`.trim(), label);
    b.type = 'button';
    b.addEventListener('click', () => { onClick().catch(e => banner(e.message)); });
    return b;
  }

  function reportCard(r, title) {
    const card = el('article', 'report');
    const ver = r.version != null ? ` · v${r.version}` : '';
    const label = `${title}${ver}`;
    card.append(el('h3', '', label));
    if (r.overall != null || (r.kpis && r.kpis.overall != null)) {
      const overall = r.overall != null ? r.overall : r.kpis.overall;
      card.append(el('p', 'muted', `Overall score ${overall}`));
    }
    if (r.status !== 'ready') {
      card.append(el('p', 'err', r.error || 'This report could not be made.'));
      return card;
    }
    const row = el('div', 'row');
    if (r.html_available) row.append(button('Preview', () => preview(r, label)));
    if (r.pdf_available) row.append(button('Download PDF', () => download(r, 'pdf', label), 'primary'));
    if (r.html_available) row.append(button('Download HTML', () => download(r, 'html', label)));
    card.append(row);
    if (!r.pdf_available && r.pdf_error) card.append(el('p', 'err', `PDF not made: ${r.pdf_error}`));
    return card;
  }

  // Render both reports again from the same analysis run, now that its AI findings are stored.
  async function updateWithFindings() {
    if (!lastRun) return;
    const btn = $('enrichUpdate');
    btn.disabled = true;
    btn.textContent = 'Updating both reports…';
    try {
      const pair = await call(`/buildings/${lastRun.bid}/reports/pair`, {
        method: 'POST',
        query: { async: 'true' },
        json: { framework: 'airah', project_id: lastRun.pid, run_id: lastRun.runId, formats: ['html', 'pdf'], ai_summary: lastRun.ai },
      });
      const [executive, detailed] = await Promise.all([
        waitReportRealtime(pair.executive.id, () => {}),
        waitReportRealtime(pair.detailed_gap.id, () => {}),
      ]);
      renderReports({ executive, detailed });
      btn.hidden = true;
    } catch (e) {
      banner(e.message || 'Could not update the reports.');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Update both reports with the AI findings';
    }
  }

  function renderReports(reports) {
    const box = $('reportList');
    box.textContent = '';
    box.append(reportCard(reports.executive, 'Executive report'));
    box.append(reportCard(reports.detailed, 'Detailed gap analysis'));
  }

  function latestOfKind(list, kind) {
    return list
      .filter(r => r.kind === kind && r.status === 'ready')
      .sort((a, b) => (b.version || 0) - (a.version || 0) || String(b.created_at || '').localeCompare(String(a.created_at || '')))[0]
      || null;
  }

  // Prefer the newest ready Executive + Detailed gap for the building (falls back to the pair just generated).
  async function showLatestReports(bid, fallback) {
    let executive = fallback && fallback.executive;
    let detailed = fallback && fallback.detailed;
    try {
      const list = await call(`/buildings/${bid}/reports`, { query: { latest_only: true } });
      executive = latestOfKind(list, 'executive') || executive;
      detailed = latestOfKind(list, 'detailed_gap') || detailed;
    } catch (e) { /* keep the pair from this run */ }
    if (!executive || !detailed) return false;
    currentBuildingId = bid;
    lastRun = {
      bid,
      pid: executive.project_id || (fallback && fallback.executive && fallback.executive.project_id),
      runId: executive.run_id,
      ai: !!(fallback && fallback.ai),
    };
    renderReports({ executive, detailed });
    return true;
  }

  function reset() {
    $('steps').textContent = '';
    banner('');
    // Keep LAST_BID_STORE so closing/reopening still restores reports. "Analyse again" only
    // returns to the upload form; Generate creates a new building when you run it.
    setStage(1);
    show('form');
  }

  async function askBuilding(e) {
    e.preventDefault();
    const input = $('chatIn');
    const q = input.value.trim();
    if (!q || !currentBuildingId) return;
    input.value = '';
    const log = $('chatLog');
    log.append(el('div', 'chat-msg q', q));
    const pending = el('div', 'chat-msg a', 'Thinking…');
    log.append(pending);
    log.scrollTop = log.scrollHeight;
    $('chatSend').disabled = true;
    try {
      const res = await call('/ai/chat', { method: 'POST', json: { building_id: currentBuildingId, question: q } });
      pending.textContent = res.answer || 'No answer returned.';
      if (Array.isArray(res.citations) && res.citations.length) {
        const cites = res.citations.map(c => `${c.document || 'Document'}${c.page ? ` p.${c.page}` : ''}`).join(' · ');
        pending.append(el('div', 'chat-cites', `Sources: ${cites}`));
      }
    } catch (err) {
      pending.textContent = err.message || 'Could not answer right now.';
      pending.classList.add('err');
    } finally {
      $('chatSend').disabled = false;
      log.scrollTop = log.scrollHeight;
    }
  }

  // ---------------------------------------------------------------- start

  // ---------------------------------------------------------------- currency

  function currencyCode() { return CURRENCIES.includes($('fCur').value) ? $('fCur').value : CURRENCIES[0]; }
  function currencySymbol() { return currencyCode().split('|')[0]; }

  function wireCurrency() {
    try {
      const saved = localStorage.getItem(CUR_STORE);
      if (CURRENCIES.includes(saved)) $('fCur').value = saved;
    } catch (e) { /* storage blocked: A$ */ }
    const show = () => { $('curRate').textContent = currencySymbol(); };
    $('fCur').addEventListener('change', () => {
      show();
      try { localStorage.setItem(CUR_STORE, currencyCode()); } catch (e) { /* not remembered */ }
    });
    show();
  }

  function boot() {
    wireTheme();
    wireCurrency();
    wireBox('fEnergy', 'pEnergy');
    wireBox('fManual', 'pManual');
    wireBox('fPoints', 'pPoints');
    wireSiteFields();
    $('go').addEventListener('click', generate);
    $('enrichUpdate').addEventListener('click', updateWithFindings);
    $('again').addEventListener('click', reset);
    $('back').addEventListener('click', () => { show('form'); setStage(1); });
    $('chatForm').addEventListener('submit', askBuilding);
    $('keyOk').addEventListener('click', connectWithKey);
    $('keyCancel').addEventListener('click', cancelKey);
    $('keyIn').addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); connectWithKey(); }
    });
    $('keyDlg').addEventListener('cancel', e => { e.preventDefault(); cancelKey(); });
    $('previewClose').addEventListener('click', closePreview);
    $('previewDlg').addEventListener('close', closePreview);
    checkAccess().then(async () => {
      connectEvents();
      // Reopen on Reports when this PC already has a finished run (survives close/restart).
      try {
        let bid = null;
        try { bid = localStorage.getItem(LAST_BID_STORE); } catch (e) { /* ignore */ }
        const buildings = await call('/buildings');
        const list = Array.isArray(buildings) ? buildings : (buildings.value || buildings.items || []);
        if (!bid && list[0]) bid = list[0].id;
        // Prefer a building that actually has ready reports (newest first).
        const candidates = [];
        if (bid) candidates.push(bid);
        for (const b of list) {
          if (b && b.id && !candidates.includes(b.id)) candidates.push(b.id);
        }
        let restored = false;
        let restoredName = '';
        for (const id of candidates.slice(0, 8)) {
          if (await showLatestReports(id, null)) {
            restored = true;
            const match = list.find(b => b && b.id === id);
            restoredName = (match && match.name) || '';
            try { localStorage.setItem(LAST_BID_STORE, id); } catch (e) { /* ignore */ }
            break;
          }
        }
        if (restored) {
          setStage(3);
          show('reports');
          $('chatBox').hidden = !aiLive.chat_available;
          if (restoredName) {
            banner(`Restored last reports for ${restoredName}. Upload again only if you want a new analysis.`);
          }
        }
      } catch (e) { /* first visit / empty DB: stay on the upload form */ }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
