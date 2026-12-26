(function(){
  "use strict";
  // Tres vistas (sel.view), elegidas arriba:
  //   'res'  Investigacion: los temas de la investigacion elegida (cuanto de cada
  //          unidad es cada tema y cuanto aporta cada unidad a cada tema), con el
  //          mapa;
  //   'vs'   Investigacion x Retos (por defecto): cifras clave, el mapa con los
  //          retos encima y un cuadro por reto con un punto por unidad;
  //   'ret'  Retos: el plan solo, sus retos sobre el mapa y su estructura.
  // Datos, como los escribe build_atlas.py: datasets.json (que hay), data/<id>.json
  // (unidades de un dataset), data/<id>/<plan>.json (su cruce con un plan) y
  // data/mapa.json (el mapa, comun a todos). Como archivo unico
  // (atlas_<id>.html) trae su dataset incrustado y el mapa no esta.
  var INLINE = JSON.parse(document.getElementById('bundle').textContent);
  var CH = window.AtlasCharts;
  var view = document.getElementById('view'), msg = document.getElementById('loadmsg');
  var MANIFEST = null, loaded = {}, MAPA = null, MAPA_ERR = null, mapaReq = null;
  var VIEWS = ['res', 'vs', 'ret'];
  var sel = {view: 'vs', ds: null, dom: null, plan: null, reto: null, unit: null, topic: null};
  var TQ = '';            // busqueda en la lista de temas
  var PLAN_OPEN = {};     // grupos abiertos en la estructura del plan (vista Retos)
  var TOPIC_MIN = 0.2;    // en el mapa, un tema «pesa» en una unidad desde este 20 %
  var token = 0;

  // --- utilidades -------------------------------------------------------------
  function el(tag, cls, txt, parent){
    var e = document.createElement(tag); if (cls) e.className = cls;
    if (txt != null) e.textContent = txt; if (parent) parent.appendChild(e); return e;
  }
  function status(text){ msg.textContent = text || ''; msg.hidden = !text; }
  function fetchJSON(url){
    return fetch(url).then(function(r){
      if (!r.ok) throw new Error(url + ': HTTP ' + r.status);
      return r.json();
    });
  }
  function fmt(n){ return Number(n).toLocaleString('es'); }
  function pct(x, dp){ return (x * 100).toFixed(dp === undefined ? 0 : dp) + ' %'; }
  function cap(s){ return s.charAt(0).toUpperCase() + s.slice(1); }
  function plural(noun){ return noun.replace(/ción$/, 'cione') + 's'; }
  function fem(noun){ return /ción$/.test(noun); }
  function card(title, desc){
    var c = el('section', 'card', null, view);
    el('h3', null, title, c);
    if (desc) el('p', 'desc', desc, c);
    return c;
  }

  // --- seleccion: URL y memoria del navegador ---------------------------------
  function readSel(){
    var q = {};
    try { new URLSearchParams(location.search).forEach(function(v, k){ q[k] = v; }); } catch (e) {}
    if (!q.ds) try { q = JSON.parse(localStorage.getItem('atlas-sel') || '{}'); } catch (e) {}
    return q;
  }
  function remember(){
    var q = {view: sel.view, ds: sel.ds, dom: sel.dom, plan: sel.plan};
    try { localStorage.setItem('atlas-sel', JSON.stringify(q)); } catch (e) {}
    try {
      var u = new URL(location.href);
      Object.keys(q).forEach(function(k){ u.searchParams.set(k, q[k]); });
      history.replaceState(null, '', u.toString());
    } catch (e) {}
  }
  function entry(id){ return MANIFEST.filter(function(x){ return x.id === id; })[0]; }
  function domName(E, d){ return (E.domains && E.domains[d]) || (/pub/.test(d) ? 'Publicaciones' : 'Proyectos'); }
  function planName(E, k){ return (E.plan_names && E.plan_names[k]) || k; }
  function allPlans(){
    var out = [];
    MANIFEST.forEach(function(E){ E.plans.forEach(function(k){ if (out.indexOf(k) < 0) out.push(k); }); });
    return out;
  }
  function fixSel(){
    if (VIEWS.indexOf(sel.view) < 0) sel.view = 'vs';
    // En la vista Retos se puede elegir cualquier plan: se usa el primer
    // dataset que lo tenga.
    if (sel.view === 'ret' && sel.plan && !(entry(sel.ds) || {plans: []}).plans.some(function(k){ return k === sel.plan; })){
      var hit = MANIFEST.filter(function(x){ return x.plans.indexOf(sel.plan) >= 0; })[0];
      if (hit){ sel.ds = hit.id; sel.dom = null; }
    }
    var E = entry(sel.ds) || MANIFEST[0];
    sel.ds = E.id;
    var doms = Object.keys(E.runs || E.domains);
    if (doms.indexOf(sel.dom) < 0) sel.dom = doms[0];
    if (E.plans.indexOf(sel.plan) < 0) sel.plan = E.plan || E.plans[0];
  }

  // --- selectores -------------------------------------------------------------
  function paintQuery(){
    var rs = document.getElementById('q-research'), ps = document.getElementById('q-plan');
    rs.textContent = ''; ps.textContent = '';
    MANIFEST.forEach(function(E){
      Object.keys(E.runs || E.domains).forEach(function(d){
        var o = el('option', null, E.label + ' · ' + domName(E, d), rs);
        o.value = E.id + '|' + d;
        o.selected = E.id === sel.ds && d === sel.dom;
      });
    });
    var E = entry(sel.ds);
    (sel.view === 'ret' ? allPlans() : E.plans).forEach(function(k){
      var owner = E.plans.indexOf(k) >= 0 ? E : MANIFEST.filter(function(x){ return x.plans.indexOf(k) >= 0; })[0];
      var o = el('option', null, planName(owner, k), ps);
      o.value = k; o.selected = k === sel.plan;
    });
    document.getElementById('q-research-field').hidden = sel.view === 'ret';
    document.getElementById('q-plan-field').hidden = sel.view === 'res';
    document.getElementById('q-x').hidden = sel.view !== 'vs';
    document.querySelectorAll('#views button').forEach(function(b){
      b.setAttribute('aria-pressed', String(b.dataset.view === sel.view));
    });
    document.getElementById('views').hidden = false;
    document.getElementById('query').hidden = false;
  }
  document.getElementById('views').addEventListener('click', function(ev){
    var b = ev.target.closest('button[data-view]');
    if (!b || b.dataset.view === sel.view) return;
    sel.view = b.dataset.view; sel.topic = null;
    if (sel.view === 'res') sel.reto = null;
    if (sel.view === 'ret') sel.unit = null;
    fixSel(); paintQuery(); go();
  });
  document.getElementById('q-research').addEventListener('change', function(ev){
    var v = ev.target.value.split('|');
    sel.ds = v[0]; sel.dom = v[1]; sel.reto = null; sel.unit = null;
    fixSel(); paintQuery(); go();
  });
  document.getElementById('q-plan').addEventListener('change', function(ev){
    sel.plan = ev.target.value; sel.reto = null; sel.unit = null;
    fixSel(); paintQuery(); go();
  });

  // --- carga ------------------------------------------------------------------
  function loadDataset(id){
    if (loaded[id]) return Promise.resolve(loaded[id]);
    return fetchJSON('data/' + encodeURIComponent(id) + '.json').then(function(B){ loaded[id] = B; return B; });
  }
  function loadPlan(B, key){
    B.plans = B.plans || {};
    if (B.plans[key]) return Promise.resolve(B.plans[key]);
    return fetchJSON('data/' + encodeURIComponent(B.profile.id) + '/' + encodeURIComponent(key) + '.json')
      .then(function(P){ B.plans[key] = P; return P; });
  }
  function loadMap(){
    if (!mapaReq) mapaReq = fetchJSON('data/mapa.json')
      .then(function(M){ MAPA = M; })
      .catch(function(err){ MAPA_ERR = err.message; });
    return mapaReq;
  }
  function go(){
    var t = ++token, E = entry(sel.ds);
    remember();
    if (!loaded[sel.ds]) status('Cargando ' + E.label + '…');
    loadDataset(sel.ds).then(function(B){
      if (t !== token) return;
      status('Cargando ' + planName(E, sel.plan) + '…');
      return loadPlan(B, sel.plan).then(function(){ if (t === token){ status(''); render(); } });
    }).catch(function(err){
      if (t === token) status('No se pudieron cargar los datos (' + err.message + ').');
    });
    if (!INLINE) loadMap().then(function(){ if (t === token && loaded[sel.ds]) render(); });
  }

  // --- vista --------------------------------------------------------------------
  function ctx(){
    var B = loaded[sel.ds], PF = B.profile;
    var C = (B.plans[sel.plan] || {})[sel.dom] || null;
    return {B: B, PF: PF, D: B.data[sel.dom], DP: PF.domains[sel.dom], PL: PF.plans[sel.plan], C: C};
  }
  // Cobertura de cada reto en este universo: puntos (unidades vinculadas) y
  // cuantas son relacion clara.
  function retoStats(X){
    var C = X.C, by = {};
    Object.keys(C.subs).forEach(function(k){ by[k] = {n2: 0, n1: 0, dots: []}; });
    Object.keys(C.units).forEach(function(u){
      C.units[u].forEach(function(r){
        var st = by[r[0]]; if (!st) return;
        st.dots.push({id: u, g: r[1], c: r[2], k: r[3], t: (X.D.units[u] || {}).t || u});
        if (r[1] === 2) st.n2++; else st.n1++;
      });
    });
    Object.keys(by).forEach(function(k){ by[k].dots.sort(function(a, b){ return b.g - a.g; }); });
    return by;
  }
  function selectReto(id){
    sel.reto = sel.reto === id ? null : id; sel.unit = null; render();
    var d = document.getElementById('detail'); if (d && sel.reto) d.scrollIntoView({block: 'nearest'});
  }
  function selectUnit(uid){
    sel.unit = uid; render();
    var d = document.getElementById('detail'); if (d) d.scrollIntoView({block: 'nearest'});
  }

  function render(){
    CH.hideTip();
    var X = ctx(), PF = X.PF, PL = X.PL, noun = X.DP.noun;
    view.textContent = '';
    document.title = 'Atlas · ' + (sel.view === 'ret' ? PL.short : PF.label + (sel.view === 'vs' ? ' · ' + PL.short : ''));
    document.getElementById('q-research-note').textContent = X.DP.label;
    document.getElementById('q-plan-note').textContent = PL.name + (PL.validated || sel.view === 'ret' ? '' : ' · cruce sin revisión manual');
    document.getElementById('prov').textContent = PF.extraction_footer ? 'Temas: ' + PF.extraction_footer : '';
    if (sel.view === 'res') return renderResearch(X, noun);
    if (sel.view === 'ret') return renderRetosView(X);
    var stats = X.C ? retoStats(X) : null;
    renderKpis(X, stats, noun);
    renderMap(X, stats, noun);
    if (!X.C){
      el('p', 'note', 'Todavía no hay un cruce de ' + plural(noun) + ' de ' + PF.label + ' con ' + PL.name +
        ' (scripts/analysis/ceplan_units.py --plan ' + PL.key + '). El mapa de arriba sí muestra dónde caen sus retos.', view);
      return;
    }
    renderGrid(X, stats, noun);
    renderDetail(X, stats, noun);
  }

  function renderKpis(X, stats, noun){
    var D = X.D, PL = X.PL, tiles = [[cap(plural(noun)), fmt(D.nu), X.DP.label]];
    if (stats){
      var aligned = Object.keys(X.C.units).filter(function(u){
        return X.C.units[u].some(function(r){ return r[1] === 2; });
      }).length;
      var ids = Object.keys(stats), worked = ids.filter(function(k){ return stats[k].n2 > 0; }).length;
      tiles.push(['Responden a algún reto', pct(D.nu ? aligned / D.nu : 0),
                  fmt(aligned) + ' de ' + fmt(D.nu) + ' con al menos una relación clara']);
      tiles.push(['Retos con trabajo', worked + ' de ' + ids.length,
                  (ids.length - worked) + ' sin ' + (fem(noun) ? 'ninguna ' : 'ningún ') + noun + ' con relación clara']);
    }
    kpis(tiles);
  }
  function kpis(tiles){
    var dl = el('dl', 'metrics kpis', null, view);
    tiles.forEach(function(t){
      var w = el('div', 'metric', null, dl);
      el('dt', null, t[0], w);
      var dd = el('dd', null, t[1], w); el('span', 'note', t[2], dd);
    });
  }

  // 2. ¿Que prioriza el plan y donde esta la investigacion?
  function renderMap(X, stats, noun){
    var PF = X.PF, PL = X.PL;
    var c = card('¿Qué prioriza ' + (PL.short || PL.name) + ' y dónde está la investigación?',
  'Cada punto es un proyecto o una publicación. Los ' + plural(noun) + ' de ' + PF.label + ' aparecen resaltados. Las áreas de colores ' +
  'agrupan puntos cercanos para ayudar a leer el mapa: se trazan y nombran de forma automática, no son ' +
  'una clasificación oficial. Cada reto cae junto a la investigación que más se le parece. ' +
  'Haz clic en un reto para ver qué ' + plural(noun) + ' lo responden.');
    if (!MAPA){
      el('p', 'note', INLINE ? 'El mapa no viene en el archivo único; está en el atlas publicado.' :
        MAPA_ERR ? 'No se pudo cargar el mapa (' + MAPA_ERR + ').' : 'Cargando el mapa…', c);
      return;
    }
    var P = MAPA.plans[sel.plan];
    if (!P){ el('p', 'note', 'Este plan todavía no está en el mapa (research_map.py place).', c); return; }
    var dsI = MAPA.datasets.indexOf(sel.ds), domI = (MAPA.domains || []).indexOf(sel.dom);
    var linked = {};
    if (sel.reto && X.C) Object.keys(X.C.units).forEach(function(u){
      if (X.C.units[u].some(function(r){ return r[0] === sel.reto; })) linked[u] = true;
    });
    var secName = {};
    MAPA.sectors.forEach(function(s){ secName[s.id] = s.name; });
    var mine = function(u){ return u[3] === dsI && (domI < 0 || u[4] === domI); };
    var units = MAPA.units.map(function(u){
      return {x: u[0], y: u[1], cls: mine(u) ? (linked[u[5]] ? 'lk' : 'hi') : 'bg'};
    });
    var sectorLines = areaBox(dsI, domI, P, PL);
    var marks = P.retos.map(function(r){
      var st = stats && stats[r.id];
      return {x: r.x, y: r.y, far: r.far, sel: r.id === sel.reto,
              lines: [r.l, P.l1[r.o] || r.o, 'Área: ' + secName[r.s],
                      st ? st.n2 + ' ' + plural(noun) + ' con relación clara' : '',
                      r.near.length ? 'Investigación más parecida: ' + CH.clip(r.near[0], 90) : ''],
              onClick: X.C ? function(){ selectReto(r.id); } : null};
    });
    CH.scatterMap(c, {sectors: MAPA.sectors, units: units, layers: [{label: 'Retos de ' + PL.short, marks: marks}],
                      hiLabel: X.PF.label + ' · ' + plural(noun),
                      lkLabel: cap(plural(noun)) + ' que responden al reto elegido',
                      sectorLines: sectorLines,
                      // «Restablecer» tambien quita el reto o la unidad elegidos.
                      onReset: function(){ sel.reto = null; sel.unit = null; render(); },
                      aria: 'Mapa de la investigación con los retos de ' + PL.name});
  }

  // Recuadro de cada area del mapa (al pasar el puntero): cuantos puntos de cada
  // tipo tiene y, si hay plan, cuantos de sus retos caen en ella. dsI/domI
  // marcan el universo resaltado (-1: ninguno).
  function areaBox(dsI, domI, P, PL){
    var bySec = {}, retosBySec = {};
    MAPA.units.forEach(function(u){
      var k = u[3] + '|' + u[4], s = bySec[u[2]] = bySec[u[2]] || {};
      s[k] = (s[k] || 0) + 1;
    });
    if (P) P.retos.forEach(function(r){ retosBySec[r.s] = (retosBySec[r.s] || 0) + 1; });
    function kindLabel(k){
      var p = k.split('|'), E = entry(MAPA.datasets[+p[0]]), d = (MAPA.domains || [])[+p[1]];
      return (E ? E.label : MAPA.datasets[+p[0]]) + ' · ' + (E ? domName(E, d) : d);
    }
    return function(sec){
      var s = bySec[sec.id] || {}, mineKey = dsI + '|' + domI;
      var kinds = Object.keys(s).sort(function(a, b){
        return ((b === mineKey) - (a === mineKey)) || (s[b] - s[a]);
      });
      return [sec.name, fmt(sec.n) + ' proyectos y publicaciones'].concat(kinds.map(function(k){
        return kindLabel(k) + ': ' + fmt(s[k]) + (k === mineKey ? ' (resaltados)' : '');
      }), P ? ['Retos de ' + PL.short + ': ' + (retosBySec[sec.id] || 0)] : []);
    };
  }
  function mapMissing(c){
    if (MAPA) return false;
    el('p', 'note', INLINE ? 'El mapa no viene en el archivo único; está en el atlas publicado.' :
      MAPA_ERR ? 'No se pudo cargar el mapa (' + MAPA_ERR + ').' : 'Cargando el mapa…', c);
    return true;
  }

  // 3. ¿Cuanto trabajo responde a cada reto?
  function renderGrid(X, stats, noun){
    var C = X.C, PL = X.PL;
    var c = card('¿Cuánto trabajo responde a cada reto?',
      'Cada cuadro es un reto del ' + PL.name + '. Cada ' +
      'punto es un' + (fem(noun) ? 'a ' : ' ') + noun + ' vinculad' + (fem(noun) ? 'a' : 'o') + '. Un cuadro con ' +
      'pocos puntos es un reto que casi nadie trabaja. Haz clic en un cuadro para ver la lista, o en ' +
      'un punto para ver ' + (fem(noun) ? 'esa ' : 'ese ') + noun + '.');
    var groups = Object.keys(C.on).sort().map(function(on){
      return {key: on, label: C.on[on], cells: Object.keys(C.subs)
        .filter(function(k){ return C.subs[k].o === on; })
        .sort(function(a, b){ return a.localeCompare(b, 'es', {numeric: true}); })
        .map(function(k){
          var st = stats[k];
          return {id: k, label: C.subs[k].l, n2: st.n2, n1: st.n1, dots: st.dots};
        })};
    });
    CH.dotGrid(c, groups, {leaves: 'retos', nouns: plural(noun), selected: sel.reto, stateKey: sel.plan,
                           onCell: selectReto, onDot: function(u){ selectUnit(u); }});
    CH.tableView(c, [PL.level1_long, 'Reto', 'Relación clara', 'Tangencial'],
      groups.reduce(function(acc, g){
        return acc.concat(g.cells.map(function(x){ return [g.label, x.label, x.n2, x.n1]; }));
      }, []), [0, 0, 1, 1]);
  }

  // Detalle: el reto elegido (sus unidades) o la unidad elegida (sus retos).
  function renderDetail(X, stats, noun){
    var C = X.C, D = X.D, PL = X.PL;
    var box = el('section', 'card detail', null, view); box.id = 'detail';
    function pill(g){ return el('span', 'pill g' + g, g === 2 ? 'clara' : 'tangencial'); }
    function meta(u){ return [u.y || '', u.g || ''].filter(Boolean).join(' · '); }
    // Las dos medidas del cruce (ceplan_units.py, lb_membership): contencion =
    // cuanto de la unidad es el reto; contribucion = cuanto del reto aporta.
    var C_LBL = 'Cuánto ' + (fem(noun) ? 'de la ' : 'del ') + noun + ' es este reto', K_LBL = 'Cuánto del reto aporta';
    function qTable(parent, heads){
      var wrap = el('div', 'tablewrap', null, parent), tbl = el('table', null, null, wrap);
      var hr = el('tr', null, null, el('thead', null, null, tbl));
      heads.forEach(function(x){ var th = el('th', x[1], x[0], hr); if (x[2]) el('span', 'hint', x[2], th); });
      return el('tbody', null, null, tbl);
    }
    if (sel.unit){
      var u = D.units[sel.unit] || {t: sel.unit};
      el('p', 'eyebrow', cap(noun), box);
      el('h3', null, u.t || sel.unit, box);
      if (meta(u)) el('p', 'unit-meta', meta(u), box);
      var rows = (C.units[sel.unit] || []).slice().sort(function(a, b){ return (b[1] - a[1]) || (b[2] - a[2]); });
      el('p', 'desc', rows.length ? 'Responde a ' + rows.length + ' ' + (rows.length === 1 ? 'reto' : 'retos') + ':' :
        'No tiene relación con ningún reto del ' + PL.name + '.', box);
      if (!rows.length) return;
      var maxKu = rows.reduce(function(m, r){ return Math.max(m, r[3]); }, 0.0001);
      var tbu = qTable(box, [['Reto'], ['Relación'], [C_LBL, 'c', 'barra sobre 100 %'],
                             [K_LBL, 'k', 'a escala del mayor de la tabla']]);
      rows.forEach(function(r){
        var s = C.subs[r[0]]; if (!s) return;
        var tr = el('tr', null, null, tbu), td = el('td', null, null, tr);
        var b = el('button', 'linkish', s.l, td); b.type = 'button';
        b.addEventListener('click', function(){ selectReto(r[0]); });
        el('span', 'unit-meta', C.on[s.o] || s.o, td);
        el('td', null, null, tr).appendChild(pill(r[1]));
        tr.appendChild(barCell('c', r[2], 1)); tr.appendChild(barCell('k', r[3], maxKu));
      });
      el('p', 'note', 'La primera barra suma 100 % en ' + (fem(noun) ? 'esta ' : 'este ') + noun + ': es cómo se reparte ' +
        'entre los retos a los que responde. La segunda dice qué parte de todo el trabajo de ' + X.PF.label +
        ' sobre cada reto viene de ' + (fem(noun) ? 'esta ' : 'este ') + noun + '.', box);
      return;
    }
    if (!sel.reto){
      el('p', 'note', 'Elige un reto en el mapa o en los cuadros para ver qué ' + plural(noun) +
        ' lo responden.', box);
      return;
    }
    var s = C.subs[sel.reto], st = stats[sel.reto];
    el('p', 'eyebrow', 'Reto · ' + (C.on[s.o] || s.o), box);
    el('h3', null, s.l, box);
    el('p', 'desc', st.n2 + ' ' + plural(noun) + ' con relación clara' + (st.n1 ? ' y ' + st.n1 + ' tangenciales' : '') + '.', box);
    if (!st.dots.length){
      el('p', 'note', (fem(noun) ? 'Ninguna ' : 'Ningún ') + noun + ' de ' + X.PF.label + ' responde a este reto.', box);
      return;
    }
    var dots = st.dots.slice().sort(function(a, b){ return (b.g - a.g) || (b.k - a.k); });
    var maxKr = dots.reduce(function(m, d){ return Math.max(m, d.k); }, 0.0001);
    var tb = qTable(box, [[cap(noun)], ['Relación'], [K_LBL, 'k', 'a escala del mayor de la tabla'],
                          [C_LBL, 'c', 'barra sobre 100 %']]);
    dots.forEach(function(d){
      var tr = el('tr', null, null, tb), td = el('td', null, null, tr), u = D.units[d.id] || {};
      var b = el('button', 'linkish', d.t, td); b.type = 'button';
      b.addEventListener('click', function(){ selectUnit(d.id); });
      if (meta(u)) el('span', 'unit-meta', meta(u), td);
      el('td', null, null, tr).appendChild(pill(d.g));
      tr.appendChild(barCell('k', d.k, maxKr)); tr.appendChild(barCell('c', d.c, 1));
    });
    el('p', 'note', 'La primera barra dice qué parte de todo el trabajo de ' + X.PF.label + ' sobre este reto viene de cada ' +
      noun + ' (entre ' + (fem(noun) ? 'todas' : 'todos') + ' suman 100 %). La segunda, cuánto de ' + (fem(noun) ? 'esa ' : 'ese ') +
      noun + ' se dedica a este reto: ' + (fem(noun) ? 'la' : 'el') + ' que más aporta no es siempre ' +
      (fem(noun) ? 'la' : 'el') + ' que más se dedica.', box);
  }


  // ===========================================================================
  // Vista «Investigacion»: los temas propios de la investigacion elegida.
  // Cada unidad se reparte entre varios temas; dos medidas por celda:
  //   C = cuanto de la unidad es el tema (suma 100 % en cada unidad);
  //   K = cuanto del tema aporta la unidad (suma 100 % en cada tema).
  // D.cells = [[unidad, tema, C, K], ...], como lo escribe build_atlas.py.
  // ===========================================================================
  function topicIndex(D){
    if (D._idx) return D._idx;
    var byTopic = {}, byUnit = {};
    D.cells.forEach(function(r){
      (byTopic[r[1]] = byTopic[r[1]] || []).push({u: r[0], c: r[2], k: r[3]});
      (byUnit[r[0]] = byUnit[r[0]] || []).push({t: r[1], c: r[2], k: r[3]});
    });
    Object.keys(byTopic).forEach(function(t){ byTopic[t].sort(function(a, b){ return b.k - a.k; }); });
    Object.keys(byUnit).forEach(function(u){ byUnit[u].sort(function(a, b){ return b.c - a.c; }); });
    return (D._idx = {byTopic: byTopic, byUnit: byUnit});
  }
  function fold(s){ return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); }
  function dec(x, dp){ return Number(x).toLocaleString('es', {minimumFractionDigits: dp, maximumFractionDigits: dp}); }
  function barCell(cls, value, scale){
    var td = el('td', cls), w = el('div', 'bar', null, td), tr = el('div', 'track', null, w), i = el('i', null, null, tr);
    i.style.width = Math.max(value > 0 ? 1.5 : 0, Math.min(100, value / scale * 100)) + '%';
    el('span', 'val', pct(value, value < 0.01 ? 2 : 1), w);
    return td;
  }
  function selectTopic(tid){
    sel.topic = tid; sel.unit = null; render();
    var d = document.getElementById('tdetail'); if (d) d.scrollIntoView({block: 'nearest'});
  }
  function selectResUnit(uid){
    sel.unit = uid; render();
    var d = document.getElementById('tdetail'); if (d) d.scrollIntoView({block: 'nearest'});
  }

  function renderResearch(X, noun){
    var D = X.D, I = topicIndex(D);
    kpis([[cap(plural(noun)), fmt(D.nu), X.DP.label],
          ['Temas', fmt(D.nt), 'propios de este universo, nombrados a partir de sus ' + plural(noun)],
          ['Temas por ' + noun, dec(D.mt, 1), 'temas efectivos en promedio: entre cuántos se reparte de verdad cada ' + noun],
          ]);
    renderResearchMap(X, I, noun);
    renderTopics(X, I, noun);
  }

  function renderResearchMap(X, I, noun){
    var PF = X.PF;
    var c = card('¿Dónde está la investigación?',
      'Cada punto es un proyecto o una publicación, junto a los más parecidos por su contenido; los ' +
      plural(noun) + ' de ' + PF.label + ' aparecen resaltados. Las áreas agrupan puntos cercanos para ayudar a ' +
      'leer el mapa. Considere que se trazan y nombran de forma automática, no son una clasificación oficial. Elige un tema ' +
      'en la lista de abajo para ver dónde están sus ' + plural(noun) + '.');
    if (mapMissing(c)) return;
    var dsI = MAPA.datasets.indexOf(sel.ds), domI = (MAPA.domains || []).indexOf(sel.dom);
    var strong = {}, lk;
    if (sel.unit){
      strong[sel.unit] = true;
      lk = cap(noun) + ' elegid' + (fem(noun) ? 'a' : 'o');
    } else if (sel.topic){
      (I.byTopic[sel.topic] || []).forEach(function(r){ if (r.c >= TOPIC_MIN) strong[r.u] = true; });
      lk = cap(plural(noun)) + ' donde el tema elegido es el ' + pct(TOPIC_MIN) + ' o más';
    }
    var mine = function(u){ return u[3] === dsI && (domI < 0 || u[4] === domI); };
    CH.scatterMap(c, {sectors: MAPA.sectors, layers: [],
      units: MAPA.units.map(function(u){
        return {x: u[0], y: u[1], cls: mine(u) ? (strong[u[5]] ? 'lk' : 'hi') : 'bg'};
      }),
      hiLabel: PF.label + ' · ' + plural(noun), lkLabel: lk,
      sectorLines: areaBox(dsI, domI, null, null),
      onReset: function(){ sel.topic = null; sel.unit = null; render(); },
      aria: 'Mapa de la investigación'});
  }

  function renderTopics(X, I, noun){
    var D = X.D;
    var c = card('Temas de la investigación',
      'Cada ' + noun + ' se reparte entre varios temas. Para cada ' + noun + ' y cada tema hay dos medidas, ' +
      'que responden preguntas distintas:');
    var lg = el('div', 'legend', null, c);
    [['contain', 'Cuánto del ' + noun + ' es este tema',
      'Suma 100 % en cada ' + noun + '. Responde «¿de qué trata?»: un valor alto dice que el tema es el centro del ' +
      noun + ', no algo que toca de paso.'],
     ['contrib', 'Cuánto del tema aporta ' + (fem(noun) ? 'la ' : 'el ') + noun,
      'Suma 100 % en cada tema. Responde «¿quién sostiene este tema?».']].forEach(function(x){
      var dv = el('div', 'dir ' + x[0], null, lg);
      el('h3', null, x[1], dv); el('p', null, x[2], dv);
    });
    var ex = el('div', 'explorer', null, c);
    var left = el('div', 'panel', null, ex), head = el('div', 'panel-head', null, left);
    el('h2', null, 'Temas', head);
    var count = el('span', 'count', null, head);
    var sb = el('div', 'searchbox', null, left), q = el('input', null, null, sb);
    q.type = 'search'; q.placeholder = 'Buscar tema o ' + noun + '…'; q.value = TQ;
    q.setAttribute('aria-label', 'Buscar tema o ' + noun); q.autocomplete = 'off';
    var list = el('div', 'list', null, left);
    var right = el('div', 'panel', null, ex), det = el('div', 'detail', null, right);
    det.id = 'tdetail';

    var maxEq = 0;
    Object.keys(D.topics).forEach(function(t){ maxEq = Math.max(maxEq, D.topics[t].eq); });
    var byEq = Object.keys(D.topics).filter(function(t){ return D.topics[t].n > 0; })
      .sort(function(a, b){ return D.topics[b].eq - D.topics[a].eq; });
    function paintList(){
      list.textContent = '';
      var f = fold(TQ.trim()), rows = byEq.filter(function(t){ return !f || fold(D.topics[t].l).indexOf(f) >= 0; })
        .map(function(t){ return {kind: 't', id: t}; });
      if (f.length >= 2) rows = rows.concat(Object.keys(D.units).filter(function(u){
        return fold(D.units[u].t).indexOf(f) >= 0; }).slice(0, 80).map(function(u){ return {kind: 'u', id: u}; }));
      count.textContent = rows.length + (f ? ' resultados' : ' temas');
      rows.forEach(function(r){
        var b = el('button', 'row', null, list); b.type = 'button';
        var cur = r.kind === 't' ? (sel.topic === r.id && !sel.unit) : sel.unit === r.id;
        b.setAttribute('aria-current', String(cur));
        if (r.kind === 't'){
          var t = D.topics[r.id];
          el('span', 'name', t.l, b);
          var m = el('div', 'meta', null, b), tr = el('div', 'track', null, m), i = el('i', null, null, tr);
          tr.style.setProperty('--bar', 'var(--contain)');
          i.style.width = Math.max(2, t.eq / maxEq * 100) + '%';
          el('span', 'val', dec(t.eq, 1) + ' eq. · ' + t.n + ' ' + noun.slice(0, 4) + '.', m);
          b.addEventListener('click', function(){ selectTopic(r.id); });
        } else {
          var u = D.units[r.id];
          el('span', 'name', u.t, b);
          el('div', 'meta', null, b).appendChild(el('span', 'val', cap(noun) + (u.y ? ' · ' + u.y : '') + (u.g ? ' · ' + u.g : '')));
          b.addEventListener('click', function(){ selectResUnit(r.id); });
        }
      });
    }
    q.addEventListener('input', function(){ TQ = q.value; paintList(); });
    paintList();
    renderTopicDetail(X, I, noun, det);
  }

  function renderTopicDetail(X, I, noun, box){
    var D = X.D;
    function meta(u){ return [u.y || '', u.g || ''].filter(Boolean).join(' · '); }
    function chips(items){
      var ch = el('div', 'chips', null, box);
      items.forEach(function(x){ var s = el('span', 'chip', x[0] + ' ', ch); el('b', null, String(x[1]), s); });
    }
    function table(heads){
      var wrap = el('div', 'tablewrap', null, box), tbl = el('table', null, null, wrap);
      var hr = el('tr', null, null, el('thead', null, null, tbl));
      heads.forEach(function(x){ var th = el('th', x[1], x[0], hr); if (x[2]) el('span', 'hint', x[2], th); });
      return el('tbody', null, null, tbl);
    }
    var C_LBL = 'Cuánto del ' + noun + ' es este tema', K_LBL = 'Cuánto del tema aporta';
    if (sel.unit){
      var u = D.units[sel.unit] || {t: sel.unit}, rows = I.byUnit[sel.unit] || [];
      var back = el('button', 'linkish back', '← volver a ' + (sel.topic ? 'el tema' : 'los temas'), box);
      back.type = 'button';
      back.addEventListener('click', function(){ sel.unit = null; render(); });
      el('p', 'eyebrow', cap(noun), box);
      el('h3', null, u.t, box);
      if (meta(u)) el('p', 'unit-meta', meta(u), box);
      chips([['Temas con presencia', rows.length], ['Temas efectivos', u.eff != null ? dec(u.eff, 2) : '—']]);
      var maxK = rows.reduce(function(m, r){ return Math.max(m, r.k); }, 0.0001);
      var tb = table([['Tema'], [C_LBL, 'c', 'barra sobre 100 %'], [K_LBL, 'k', 'a escala del mayor de la tabla']]);
      rows.forEach(function(r){
        var tr = el('tr', null, null, tb), td = el('td', null, null, tr);
        var b = el('button', 'linkish', (D.topics[r.t] || {l: r.t}).l, td); b.type = 'button';
        b.addEventListener('click', function(){ selectTopic(r.t); });
        tr.appendChild(barCell('c', r.c, 1)); tr.appendChild(barCell('k', r.k, maxK));
      });
      el('p', 'note', 'La primera columna suma 100 % en ' + (fem(noun) ? 'esta ' : 'este ') + noun + ': es cómo se reparte su ' +
        'contenido. La segunda compara ' + (fem(noun) ? 'esta ' : 'este ') + noun + ' con ' + (fem(noun) ? 'todas las demás' : 'todos los demás') +
        ' dentro de cada tema.', box);
      var go2 = el('button', 'linkish more', 'Ver a qué retos responde →', box); go2.type = 'button';
      go2.addEventListener('click', function(){ sel.view = 'vs'; sel.reto = null; sel.topic = null; fixSel(); paintQuery(); go(); });
      return;
    }
    if (!sel.topic){
      el('h3', null, 'Elige un tema', box);
      el('p', 'desc', 'La lista ordena los ' + fmt(D.nt) + ' temas por tamaño: cuántos ' + plural(noun) + ' enteros ' +
        'suman entre todos (equivalentes, «eq.»). También puedes buscar ' + (fem(noun) ? 'una ' : 'un ') + noun +
        ' por su título para ver cómo se reparte entre temas.', box);
      return;
    }
    var t = D.topics[sel.topic], all = I.byTopic[sel.topic] || [], top = all.slice(0, 40);
    el('p', 'eyebrow', 'Tema', box);
    el('h3', null, t.l, box);
    if (t.d) el('p', 'desc', t.d, box);
    chips([['Del total', pct(t.sh, 1)], [cap(plural(noun)) + ' que lo tocan', t.n],
           [cap(plural(noun)) + ' equivalentes', dec(t.eq, 1)], ['Temas extraídos que lo componen', t.v]]);
    var maxK2 = top.length ? top[0].k : 1;
    var tb2 = table([[cap(noun)], [K_LBL, 'k', 'a escala del mayor de la tabla'], [C_LBL, 'c', 'barra sobre 100 %']]);
    top.forEach(function(r){
      var u2 = D.units[r.u] || {t: r.u}, tr = el('tr', null, null, tb2), td = el('td', null, null, tr);
      var b = el('button', 'linkish', u2.t, td); b.type = 'button';
      b.addEventListener('click', function(){ selectResUnit(r.u); });
      if (meta(u2)) el('span', 'unit-meta', meta(u2), td);
      tr.appendChild(barCell('k', r.k, maxK2)); tr.appendChild(barCell('c', r.c, 1));
    });
    if (all.length > 40) el('p', 'note', 'Se muestran ' + (fem(noun) ? 'las 40 que' : 'los 40 que') + ' más aportan, de ' + all.length + '.', box);
    el('p', 'note', 'Las dos columnas rara vez coinciden: ' + (fem(noun) ? 'la ' : 'el ') + noun + ' que más aporta al tema no es ' +
      'siempre ' + (fem(noun) ? 'la' : 'el') + ' que más se dedica a él.', box);
  }

  // ===========================================================================
  // Vista «Retos»: el plan solo. Sus retos sobre el mapa (con toda la
  // investigacion de fondo, sin resaltar ninguna) y su estructura.
  // ===========================================================================
  function planRetos(X){
    var P = MAPA && MAPA.plans[sel.plan];
    if (P) return {P: P, list: P.retos, l1: P.l1};
    if (!X.C) return null;
    return {P: null, l1: X.C.on, list: Object.keys(X.C.subs).map(function(k){
      var s = X.C.subs[k]; return {id: k, l: s.l, o: s.o, t: s.t, near: []};
    })};
  }
  function renderRetosView(X){
    var PL = X.PL, R = planRetos(X);
    if (!R){ el('p', 'note', 'Este plan todavía no está en el mapa ni tiene un cruce cargado.', view); return; }
    var groups = {};
    R.list.forEach(function(r){ (groups[r.o] = groups[r.o] || []).push(r); });
    var far = R.list.filter(function(r){ return r.far; }).length;
    kpis([['Retos', fmt(R.list.length), PL.name],
          [cap(PL.level1_plural), fmt(Object.keys(groups).length), 'agrupan los retos del plan'],
          ['Lejos de toda la investigación', fmt(far), 'retos sin ningún proyecto o publicación con contenido parecido']]);

    var c = card('¿Dónde caen los retos de ' + PL.short + '?',
      'El fondo es toda la investigación analizada (PUCP y ECOTEC). Cada reto cae junto a la investigación que más se ' +
      'le parece por su contenido, así que el mapa muestra hacia qué temas apunta el plan. Haz clic en un reto para ver su detalle.');
    if (!mapMissing(c) && R.P){
      var secName = {};
      MAPA.sectors.forEach(function(s){ secName[s.id] = s.name; });
      CH.scatterMap(c, {sectors: MAPA.sectors,
        units: MAPA.units.map(function(u){ return {x: u[0], y: u[1], cls: 'bg'}; }),
        bgLabel: 'Investigación analizada',
        layers: [{label: 'Retos de ' + PL.short, marks: R.list.map(function(r){
          return {x: r.x, y: r.y, far: r.far, sel: r.id === sel.reto,
                  lines: [r.l, R.l1[r.o] || r.o, r.t || '', 'Área: ' + secName[r.s]],
                  onClick: function(){ selectReto(r.id); }};
        })}],
        sectorLines: areaBox(-1, -1, R.P, PL),
        onReset: function(){ sel.reto = null; render(); },
        aria: 'Mapa con los retos de ' + PL.name});
    }

    var sc = card('Los retos del ' + PL.name,
      'Cómo se organiza el plan: ' + Object.keys(groups).length + ' ' + PL.level1_plural + ' y ' + R.list.length +
      ' retos, ' + PL.source + '. Haz clic en un reto para ver su detalle.');
    var tools = el('div', 'dg-tools plan-tools', null, sc);
    var dets = [];
    [['Expandir todo', true], ['Contraer todo', false]].forEach(function(x){
      var b = el('button', 'linkish', x[0], tools); b.type = 'button';
      b.addEventListener('click', function(){ dets.forEach(function(d){ d.open = x[1]; }); });
    });
    Object.keys(groups).sort(function(a, b){ return a.localeCompare(b, 'es', {numeric: true}); }).forEach(function(on){
      var key = sel.plan + '|' + on, list = groups[on];
      var hasSel = list.some(function(r){ return r.id === sel.reto; });
      var d = el('details', 'plan-on', null, sc); dets.push(d);
      d.open = hasSel || !!PLAN_OPEN[key];
      d.addEventListener('toggle', function(){ PLAN_OPEN[key] = d.open; });
      var sm = el('summary', null, null, d);
      el('span', 'nm', R.l1[on] || on, sm);
      el('span', 'ct', list.length + ' retos', sm);
      var byTema = {};
      list.forEach(function(r){ (byTema[r.t || ''] = byTema[r.t || ''] || []).push(r); });
      Object.keys(byTema).forEach(function(t){
        if (t) el('div', 'tema-h', t, d);
        var ul = el('ul', 'plan-retos', null, d);
        byTema[t].forEach(function(r){
          var li = el('li', r.id === sel.reto ? 'sel' : null, null, ul);
          var b = el('button', 'linkish', r.l, li); b.type = 'button';
          b.setAttribute('aria-pressed', String(r.id === sel.reto));
          b.addEventListener('click', function(){ selectReto(r.id); });
        });
      });
    });

    var box = el('section', 'card detail', null, view); box.id = 'detail';
    var r = sel.reto && R.list.filter(function(x){ return x.id === sel.reto; })[0];
    if (!r){ el('p', 'note', 'Elige un reto en el mapa o en la lista para ver su detalle.', box); return; }
    el('p', 'eyebrow', 'Reto · ' + (R.l1[r.o] || r.o), box);
    el('h3', null, r.l, box);
    if (r.t) el('p', 'unit-meta', r.t, box);
    if (R.P && MAPA){
      var sn = MAPA.sectors.filter(function(s){ return s.id === r.s; })[0];
      if (sn) el('p', 'desc', 'En el mapa cae en el área «' + sn.name + '».', box);
    }
    if (r.far) el('p', 'note', 'Ningún proyecto ni publicación analizado se le parece lo suficiente: está lejos de toda la investigación.', box);
    if (r.near && r.near.length){
      el('h4', 'sub-h', 'La investigación más parecida', box);
      var ul = el('ul', 'near', null, box);
      r.near.forEach(function(t){ el('li', null, t, ul); });
      el('p', 'note', 'Los proyectos o publicaciones (de PUCP o ECOTEC) cuyo contenido más se parece al reto. Parecerse no es ' +
        'lo mismo que responderlo: eso lo dice la vista Investigación × Retos.', box);
    }
    var more = el('button', 'linkish more', 'Ver qué investigación lo responde →', box); more.type = 'button';
    more.addEventListener('click', function(){ sel.view = 'vs'; sel.unit = null; fixSel(); paintQuery(); go(); });
  }

  // --- ayuda («?») ------------------------------------------------------------
  var help = document.getElementById('help');
  document.getElementById('help-open').addEventListener('click', function(){
    renderHelp();
    if (help.showModal) help.showModal(); else help.setAttribute('open', '');
  });
  document.getElementById('help-close').addEventListener('click', function(){
    if (help.close) help.close(); else help.removeAttribute('open');
  });
  function renderHelp(){
    var body = document.getElementById('help-body');
    body.textContent = '';
    if (!loaded[sel.ds]) return;
    var X = ctx(), PL = X.PL, C = X.C, noun = X.DP.noun;
    function sec(title){ var s = el('section', null, null, body); el('h3', null, title, s); return s; }
    var a = sec('Qué se compara');
    el('p', null, 'A la izquierda, ' + X.DP.label.charAt(0).toLowerCase() + X.DP.label.slice(1) + ' (' + fmt(X.D.nu) +
      ' ' + plural(noun) + '). A la derecha, los retos ' + PL.source + ' (en el plan se llaman ' + PL.leaves + ').', a);
    if (X.PF.extraction_html){
      var p = el('p', null, null, a); p.innerHTML = X.PF.extraction_html;   // texto propio de atlas_profiles.py
    }
    var b = sec('Cómo se vincula cada ' + noun + ' con los retos');
    el('p', null, 'Primero se buscan los retos más parecidos a cada ' + noun + ' por su contenido ' +
      '(similitud de embeddings' + (C ? ', desde ' + C.floor : '') + '). Después un modelo de lenguaje' +
      (C && C.judge ? ' (' + C.judge + ')' : '') + ' lee ' + (fem(noun) ? 'la ' : 'el ') + noun + ' y califica cada ' +
      'reto candidato: 2 = relación clara, 1 = tangencial, 0 = ninguna. Las cifras cuentan las relaciones claras.', b);
    if (PL.validation) el('p', 'note', PL.validation, b);
    if (PL.foreign) el('p', 'note', PL.foreign, b);
    var m = sec('Cómo se arma el mapa');
    el('p', null, MAPA ? 'Un mapa 2D de ' + fmt(MAPA.units.length) + ' proyectos y publicaciones (' +
      MAPA.params.method + ', semilla fija, versión ' + MAPA.version + '). Es el mismo para todos los planes y no ' +
      'cambia al agregar uno. Cada reto va al promedio, ponderado por similitud, de la posición de sus ' +
      MAPA.params.k + ' unidades (proyectos o publicaciones) más parecidas; las áreas se nombran por sus temas.' :
      'El mapa no está disponible en esta versión.', m);
  }

  // --- arranque ---------------------------------------------------------------
  function start(list){
    MANIFEST = list;
    var q = readSel();
    sel.view = q.view || 'vs'; sel.ds = q.ds; sel.dom = q.dom; sel.plan = q.plan;
    fixSel(); paintQuery(); go();
  }
  if (INLINE){
    var PF = INLINE.profile;
    loaded[PF.id] = INLINE;
    var dom = {}; PF.order.forEach(function(d){ dom[d] = PF.domains[d].tab; });
    var names = {}; PF.plan_order.forEach(function(k){ names[k] = PF.plans[k].title || PF.plans[k].short; });
    start([{id: PF.id, label: PF.label, domains: dom, plans: PF.plan_order, plan: PF.plan_default, plan_names: names}]);
  } else {
    fetchJSON('datasets.json').then(function(M){ start(M.datasets); }).catch(function(){
      status(location.protocol === 'file:' ?
        'Abierta desde el disco, el navegador no deja que la página lea sus datos. Abre el archivo ' +
        'único atlas_<dataset>.html, o sirve esta carpeta (python -m http.server).' :
        'No se pudo cargar la lista de datasets (datasets.json).');
    });
  }
})();
