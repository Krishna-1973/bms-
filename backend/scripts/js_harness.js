/* Injected into legacy/original.html to run one scenario through the original browser engine and dump the results in
   the shape of tests/fixtures/baseline_*.json. Used by scripts/js_baselines.py. */
(() => {
  const SITE = { name: 'sName', currency: 'sCur', area: 'sArea', hours: 'sHours', bench: 'sBench', hvac: 'sHvac', dem: 'sDem',
    gas_heat: 'sGasHeat', tower_w: 'sTowerW', wat_rate: 'sWatRate', gas_rate: 'sGasRate', rate: 'sRate' };
  const FIN = { pt: 'fPt', cx: 'fCx', plat: 'fPlat', tar: 'fTar', esc: 'fEsc', disc: 'fDisc', yrs: 'fYrs', grid: 'fGrid', gas_co2: 'fGasCo2' };

  const reset = el => {
    delete el.dataset.user;
    if (el.tagName === 'SELECT') [...el.options].forEach(o => { o.selected = o.defaultSelected; });
    else if (el.type === 'checkbox') el.checked = el.defaultChecked;
    else el.value = el.defaultValue;
  };

  /* the BMS point-list handler from the original ($('#ptFile') change) */
  function applyPointList(t) {
    const site = t.split(/\r?\n/).map(l => l.split(/[,\t;]/)[0].replace(/"/g, '').trim()).filter(Boolean);
    /* approved change D12: whole-word tag match (docs/VALIDATION.md) */
    WB.P.forEach(p => {
      const q = (p.stag || p.tag).replace(/-n$/, '').toLowerCase().match(/[a-z0-9]+/g);
      const rx = q ? new RegExp('(?<![a-z0-9])' + q.join('[^a-z0-9]*') + '(?![a-z0-9])', 'i') : null;
      const i = rx ? site.findIndex(s => rx.test(s)) : -1;
      if (i >= 0) ST[p.tag] = { ...ST[p.tag], s: Math.max(1, ST[p.tag].s === 3 ? 1 : ST[p.tag].s), ref: site[i], user: true };
      else if (!ST[p.tag].user && ST[p.tag].s !== 3) ST[p.tag].s = 0;
    });
  }

  const pick = (o, ks) => Object.fromEntries(ks.filter(k => k in o).map(k => [k, o[k]]));
  const nonfinite = (k, v) => (typeof v === 'number' && !isFinite(v) ? (isNaN(v) ? 'NaN' : v > 0 ? 'Infinity' : '-Infinity') : v instanceof Set ? [...v] : v);

  function dump(R) {
    const top = ['basis', 'scores', 'overall', 'annual', 'cost', 'elecCost', 'totK', 'totC', 'totG', 'totW', 'rate', 'LF', 'expLF', 'EUI',
      'swing', 'maxKva', 'avgPF', 'hvacKWh', 'reqN', 'missN', 'clauseReady', 'roleComp', 'docComp', 'align', 'senCov', 'senMapped',
      'senVer', 'outCov', 'activeFrac', 'domScore', 'costSrc', 'billSrc', 'gaps', 'corr'];
    const out = pick(R, top);
    out.basis = BASIS;
    const nums = v => (Array.isArray(v) ? v.map(x => (x && typeof x === 'object' && 'n' in x ? x.n : x)) : v);
    out.corr = R.corr.map(c => Object.fromEntries(Object.entries(c).map(([k, v]) => [k, nums(v)])));
    out.corr = R.corr.map(c => {
      const x = { ...c };
      ['fixed', 'ready'].forEach(k => { if (Array.isArray(x[k])) x[k] = x[k].map(s => (typeof s === 'object' ? s.n : s)); });
      return x;
    });
    out.strat = R.strat.map(s => ({ ...pick(s, ['n', 'status', 'rd', 'kwh', 'gkwh', 'wkl', 'cost', 'miss', 'missingRoles', 'docMissing',
      'mf', 'app', 'mgmt', 'fbMapped', 'outsMapped']), roles: [...s.roles] }));
    out.subArr = R.subArr.map(g => ({ ...pick(g, ['name', 'n', 'na', 'map', 'ver', 'cov']), missing: g.missing.map(p => p.tag) }));
    out.safeOk = R.safeOk;
    out.safeMapped = R.safeMapped;
    out.closed = R.closed.map(s => s.n);
    out.ctrl = R.ctrl.map(s => s.n);
    out.missSen = R.missSen.map(x => ({ tag: x.p.tag, u: x.u, roles: x.roles }));
    out.missW = R.missW.map(p => p.tag);
    out.g36 = R.g36 || null;
    out.S = R.S;
    out.M = R.M;
    out.F = pick(R.F, ['A', 'split', 'stratK', 'stratG', 'projAnnual', 'projEUI', 'EU', 'phases', 'capex', 'sav', 'opex', 'net', 'cf', 'cum',
      'npv', 'irr', 'payYr', 'simple', 'co2', 'co2Sav', 'life', 'ptsTotal']);
    out.NAB = R.NAB;
    out.st = Object.fromEntries(Object.entries(ST).map(([t, v]) => [t, v.s]));
    out.site = { name: $('#sName').value, cur: $('#sCur').value, area: $('#sArea').value, hours: $('#sHours').value,
      bench: $('#sBench').value, hvac: $('#sHvac').value, dem: $('#sDem').value, rate: $('#sRate').value };
    return JSON.parse(JSON.stringify(out, nonfinite));
  }

  /* spec: {basis, texts{bills,gas,water,manual}, site{field: value}, finance{no_capex, pt, ...}, nabers{on, type, ref},
     status: 'sample'|'unmapped', g36_status{st, cst}, pointlist, edits{tag: {s, ref}}} */
  window.bvdScenario = function (spec) {
    const basis = spec.basis || 'AIRAH';
    if (BASIS !== basis) setBasis(basis, false);
    if (basis === 'G36') G36WB = null;
    freshBasis(BASIS);

    Object.values(SITE).concat(Object.values(FIN), ['fNoCap', 'sNab', 'sNabType', 'sNabRef']).forEach(id => reset($('#' + id)));
    Object.entries(spec.site || {}).forEach(([k, v]) => { const el = $('#' + SITE[k]); el.value = v == null ? '' : String(v); el.dataset.user = '1'; });
    Object.entries(spec.finance || {}).forEach(([k, v]) => {
      if (k === 'no_capex') $('#fNoCap').checked = !!v;
      else $('#' + FIN[k]).value = v == null ? '' : String(v);
    });
    const nab = spec.nabers || {};
    if ('on' in nab) $('#sNab').checked = !!nab.on;
    if ('type' in nab) $('#sNabType').value = String(nab.type);
    if ('ref' in nab) $('#sNabRef').value = nab.ref == null ? '' : String(nab.ref);

    const tx = spec.texts || {};
    $('#billText').value = 'bills' in tx ? tx.bills : sampleBills();
    $('#manText').value = 'manual' in tx ? tx.manual : SAMPLE_MANUAL;
    $('#gasText').value = tx.gas || '';
    $('#watText').value = tx.water || '';

    if (spec.status === 'unmapped') { ST = {}; WB.P.forEach(p => { ST[p.tag] = { s: 0, ref: '', user: false }; }); }
    if (spec.g36_status) applyG36Status({ st: spec.g36_status.st, cst: spec.g36_status.cst || {}, n: Object.keys(spec.g36_status.st).length });
    if (spec.pointlist) applyPointList(spec.pointlist);
    Object.entries(spec.edits || {}).forEach(([t, e]) => { ST[t] = { ...ST[t], ...e, user: true }; });
    stashBasis();

    updateChips();
    run(true);
    return dump(R);
  };
})();
