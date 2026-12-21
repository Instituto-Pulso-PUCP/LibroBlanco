(function () {
  'use strict';
  // Pagina experimental: investigacion -> elemento de politica -> etapa
  // (pasos 1 a 3 del diseño de Gabriel Riega). Datos: build_experimental.py.
  // Version despejada: solo lo necesario para leer el resultado.
  var D = JSON.parse(document.getElementById('data').textContent);
  var ET = D.etapas.map(function (e) { return e.id; });
  var etName = {}; D.etapas.forEach(function (e) { etName[e.id] = e; });
  var SHORT = {ET1: 'Diagnóstico', ET2: 'Formulación', ET3: 'Planeamiento', ET4: 'Presupuesto',
               ET5: 'Implementación', ET6: 'Evaluación'};
  var sel = {reto: 'all', modo: 'pol', q: ''};

  function el(tag, cls, text, parent) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  function fmt(n) { return n.toLocaleString('es'); }
  function stage(e, parent) {
    var s = el('span', 'x-st', SHORT[e] || e, parent);
    s.setAttribute('data-e', e);
    if (etName[e]) s.title = etName[e].n;
    return s;
  }
  function inReto(r) { return sel.reto === 'all' || r === sel.reto; }
  function uniq(a) { return a.filter(function (x, i) { return a.indexOf(x) === i; }); }

  var pairsByEl = {}, pairsByUnit = {};
  D.pares.forEach(function (p) {
    (pairsByEl[p.e] = pairsByEl[p.e] || []).push(p);
    (pairsByUnit[p.u] = pairsByUnit[p.u] || []).push(p);
  });

  function readHash() {
    var h = new URLSearchParams(location.hash.slice(1));
    if (h.get('reto')) sel.reto = h.get('reto');
    if (h.get('vista')) sel.modo = h.get('vista');
  }
  function writeHash() {
    try { history.replaceState(null, '', '#reto=' + sel.reto + '&vista=' + sel.modo); } catch (e) {}
  }

  function paintRetos() {
    var box = document.getElementById('retos'); box.textContent = '';
    [{id: 'all', n: 'Todos'}].concat(D.retos).forEach(function (r) {
      var b = el('button', null, r.n, box);
      b.type = 'button'; b.setAttribute('aria-pressed', String(sel.reto === r.id));
      b.addEventListener('click', function () { sel.reto = r.id; go(); });
    });
    document.querySelectorAll('#modo button').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.modo === sel.modo));
    });
  }
  document.getElementById('modo').addEventListener('click', function (ev) {
    var b = ev.target.closest('button[data-modo]');
    if (b) { sel.modo = b.dataset.modo; go(); }
  });

  function paintKpis() {
    var pairs = D.pares.filter(function (p) { return inReto(p.r); });
    var units = uniq(pairs.map(function (p) { return p.u; })).length;
    var els = Object.keys(D.elementos).filter(function (k) { return inReto(D.elementos[k].r); });
    var covered = els.filter(function (k) { return pairsByEl[k]; }).length;
    var pols = uniq(els.map(function (k) { return D.elementos[k].pol; })).length;
    var box = document.getElementById('kpis'); box.textContent = '';
    [['Investigaciones', fmt(units)],
     ['Objetivos y servicios con investigación', covered + ' de ' + els.length],
     ['Políticas nacionales', fmt(pols)]
    ].forEach(function (t) {
      var w = el('div', 'metric', null, box);
      el('dt', null, t[0], w); el('dd', null, t[1], w);
    });
  }

  // Una fila: etapa + titulo; al abrir, la decision, el porque y una cita.
  function pairRow(p, parent, showElement) {
    var u = D.unidades[p.u] || {t: p.u}, e = D.elementos[p.e] || {};
    var d = el('details', 'x-pair', null, parent);
    var s = el('summary', null, null, d);
    stage(p.et, s);
    el('span', null, showElement ? e.t : u.t, s);
    var dl = el('dl', null, null, d);
    function row(k, v, cls) { if (!v) return; el('dt', null, k, dl); el('dd', cls || null, v, dl); }
    if (showElement) row('Política', e.pol);
    row('Decisión que alimenta', p.dec);
    row('Por qué', p.raz3);
    var q = p.ci3ok ? p.ci3 : (p.ci2ok ? p.ci2 : '');
    row('En la investigación', q ? '«' + q + '»' : '', 'x-q');
  }

  function viewPol(view) {
    var byPol = {};
    Object.keys(D.elementos).forEach(function (k) {
      var e = D.elementos[k]; if (!inReto(e.r) || !pairsByEl[k]) return;
      (byPol[e.pol] = byPol[e.pol] || []).push(k);
    });
    var pols = Object.keys(byPol).map(function (pol) {
      var n = byPol[pol].reduce(function (a, k) { return a + pairsByEl[k].length; }, 0);
      return {pol: pol, keys: byPol[pol], n: n};
    }).sort(function (a, b) { return b.n - a.n || a.pol.localeCompare(b.pol); });
    var c = el('section', 'card', null, view);
    el('p', 'x-intro', 'Cada política nacional del reto se divide en objetivos (lo que quiere lograr) y servicios ' +
       '(lo que el Estado entrega). Debajo de cada uno están las investigaciones PUCP que podrían ayudar a ' +
       'cumplirlo. La etiqueta de color dice en qué etapa de la política entraría. Haz clic en una ' +
       'investigación para ver por qué.', c);
    pols.forEach(function (P, i) {
      var d = el('details', 'x-pol', null, c);
      if (i === 0) d.open = true;
      el('summary', null, P.pol, d);
      P.keys.sort(function (a, b) { return pairsByEl[b].length - pairsByEl[a].length; })
        .forEach(function (k) {
          var e = D.elementos[k], box = el('div', 'x-el', null, d);
          var h = el('div', 'x-el-h', null, box);
          el('span', 'x-kind', e.tipo === 'servicio' ? 'Servicio' : 'Objetivo', h);
          el('span', null, e.t, h);
          var ul = el('ul', 'x-units', null, box);
          pairsByEl[k].slice().sort(function (a, b) { return b.sim - a.sim; })
            .forEach(function (p) { pairRow(p, el('li', null, null, ul), false); });
        });
    });
  }

  function viewInv(view) {
    var c = el('section', 'card', null, view);
    el('p', 'x-intro', 'La misma información, al revés: cada proyecto o publicación PUCP y los objetivos o ' +
       'servicios de política a los que podría aportar. Una investigación puede servir en etapas distintas ' +
       'según la política. Haz clic en un objetivo o servicio para ver por qué.', c);
    var input = el('input', 'x-search', null, c);
    input.type = 'search'; input.placeholder = 'Buscar por título…'; input.value = sel.q;
    var list = el('div', null, null, c);
    var LIMIT = 100;
    function paint() {
      list.textContent = '';
      var q = sel.q.toLowerCase();
      var units = uniq(D.pares.filter(function (p) { return inReto(p.r); }).map(function (p) { return p.u; }))
        .filter(function (u) { return !q || (D.unidades[u].t || '').toLowerCase().indexOf(q) >= 0; })
        .sort(function (a, b) { return D.unidades[a].t.localeCompare(D.unidades[b].t, 'es'); });
      if (!units.length) { el('p', 'note', 'Sin resultados.', list); return; }
      units.slice(0, LIMIT).forEach(function (u) {
        var box = el('div', 'x-unit', null, list), U = D.unidades[u];
        el('h4', null, U.t, box);
        var ul = el('ul', 'x-units', null, box);
        pairsByUnit[u].filter(function (p) { return inReto(p.r); })
          .forEach(function (p) { pairRow(p, el('li', null, null, ul), true); });
      });
      if (units.length > LIMIT) el('p', 'note', 'Se muestran ' + LIMIT + ' de ' + fmt(units.length) + '. Usa la búsqueda.', list);
    }
    input.addEventListener('input', function () { sel.q = input.value; paint(); });
    paint();
  }

  function viewEta(view) {
    var c = el('section', 'card', null, view);
    el('p', 'x-intro', 'Una política pasa por seis etapas, desde reconocer el problema hasta evaluar si funcionó. ' +
       'Aquí se ve en cuáles podría usarse la investigación PUCP: cada barra reparte todos los vínculos ' +
       'entre las etapas, según su color.', c);
    var leg = el('div', 'x-legend', null, c);
    D.etapas.forEach(function (e) { var w = el('span', null, null, leg); stage(e.id, w); el('span', null, ' ' + e.d, w); });
    var pairs = D.pares.filter(function (p) { return inReto(p.r); });
    function count(ps) { var o = {}; ps.forEach(function (p) { o[p.et] = (o[p.et] || 0) + 1; }); return o; }
    var rows = [
      {label: 'Objetivos', ps: pairs.filter(function (p) { return D.elementos[p.e].tipo !== 'servicio'; })},
      {label: 'Servicios', ps: pairs.filter(function (p) { return D.elementos[p.e].tipo === 'servicio'; })}];
    var g = el('div', 'x-bars', null, c);
    rows.forEach(function (r) {
      el('span', null, r.label, g);
      var t = el('div', 'x-track', null, g), counts = count(r.ps), total = r.ps.length || 1;
      ET.forEach(function (e) {
        var n = counts[e] || 0; if (!n) return;
        var s = el('div', 'x-seg', null, t);
        s.style.width = (100 * n / total) + '%';
        s.setAttribute('data-e', e);
        s.title = (SHORT[e] || e) + ': ' + n;
      });
    });
    el('p', 'note', 'Un servicio ya se presta, así que casi siempre cae en implementación.', c);
  }

  function method() {
    var box = document.getElementById('method'); box.textContent = '';
    var ul = el('ul', null, null, box);
    [
      'Cada proyecto o publicación vinculado a un reto se comparó con los objetivos y servicios de sus ' +
      'políticas nacionales. Un modelo de lenguaje aceptó el vínculo solo si podía señalar qué decisión ' +
      'cambiaría, con citas literales.',
      'Luego asignó la etapa del ciclo de la política en la que esa investigación podría entrar.',
      'Nadie ha revisado todavía estos resultados.'
    ].forEach(function (t) { el('li', null, t, ul); });
    document.getElementById('prov').textContent = 'Construido ' + D.built;
  }

  function go() {
    writeHash(); paintRetos(); paintKpis();
    var view = document.getElementById('view'); view.textContent = '';
    if (sel.modo === 'inv') viewInv(view);
    else if (sel.modo === 'eta') viewEta(view);
    else viewPol(view);
  }
  readHash();
  if (['all'].concat(D.retos.map(function (r) { return r.id; })).indexOf(sel.reto) < 0) sel.reto = 'all';
  if (['pol', 'inv', 'eta'].indexOf(sel.modo) < 0) sel.modo = 'pol';
  method(); go();
})();
