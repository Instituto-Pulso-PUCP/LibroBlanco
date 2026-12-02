/* Graficos del Atlas: SVG/HTML a mano, sin dependencias.
 *
 * Cada funcion recibe un contenedor y datos ya calculados (atlas.js decide QUE
 * se muestra; aqui solo COMO). Reglas comunes (skill dataviz):
 *   - una sola tinta: el azul PUCP en una rampa ordinal; donde hay capas (varios
 *     planes en el mapa), la forma del marcador las distingue, no solo el color;
 *   - marcas finas, contornos en hairline;
 *   - tooltip al pasar el puntero y al enfocar con teclado, valor primero;
 *   - todo texto de los datos entra con textContent;
 *   - cada grafico trae su tabla («Ver los datos como tabla»): el tooltip
 *     nunca es la unica forma de leer un valor.
 */
(function(){
  "use strict";
  var NS = 'http://www.w3.org/2000/svg';

  function h(tag, cls, text, parent){
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }
  function s(tag, attrs, parent){
    var e = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function(k){ e.setAttribute(k, attrs[k]); });
    if (parent) parent.appendChild(e);
    return e;
  }
  function clip(text, n){
    text = String(text == null ? '' : text);
    return text.length > n ? text.slice(0, n - 1).replace(/[\s,.;:]+$/, '') + '…' : text;
  }

  // --- tooltip unico --------------------------------------------------------
  var tipEl = null;
  function tip(){
    if (!tipEl){
      tipEl = h('div', 'viz-tip');
      tipEl.setAttribute('role', 'tooltip');
      tipEl.hidden = true;
      document.body.appendChild(tipEl);
    }
    return tipEl;
  }
  // lines: [valor, etiqueta, detalle...]; el primero va destacado.
  function showTip(lines, x, y){
    var t = tip();
    t.textContent = '';
    lines.filter(function(l){ return l != null && l !== ''; }).forEach(function(l, i){
      h('div', i === 0 ? 'v' : (i === 1 ? 'k' : 'd'), l, t);
    });
    t.hidden = false;
    var w = t.offsetWidth, ht = t.offsetHeight;
    var left = Math.min(x + 14, window.innerWidth - w - 8), top = y + 16;
    if (top + ht > window.innerHeight - 8) top = Math.max(8, y - ht - 12);
    t.style.left = Math.max(8, left) + 'px';
    t.style.top = top + 'px';
  }
  function hideTip(){ if (tipEl) tipEl.hidden = true; }
  // Tooltip en un elemento: puntero y teclado muestran lo mismo.
  function bindTip(el, lines){
    el.addEventListener('pointermove', function(ev){ showTip(lines(), ev.clientX, ev.clientY); });
    el.addEventListener('pointerleave', hideTip);
    el.addEventListener('focus', function(){
      var r = el.getBoundingClientRect();
      showTip(lines(), r.left + r.width / 2, r.bottom);
    });
    el.addEventListener('blur', hideTip);
  }
  function activate(el, fn){
    if (!fn) return;
    el.addEventListener('click', fn);
    el.addEventListener('keydown', function(ev){
      if (ev.key === 'Enter' || ev.key === ' '){ ev.preventDefault(); fn(); }
    });
  }

  // --- tabla gemela -----------------------------------------------------------
  function tableView(box, headers, rows, numeric){
    var det = h('details', 'viz-table', null, box);
    h('summary', null, 'Ver los datos como tabla', det);
    var wrap = h('div', 'tablewrap', null, det), tbl = h('table', null, null, wrap);
    var tr = h('tr', null, null, h('thead', null, null, tbl));
    headers.forEach(function(x, i){ h('th', numeric && numeric[i] ? 'c' : null, x, tr); });
    var tb = h('tbody', null, null, tbl);
    rows.forEach(function(r){
      var row = h('tr', null, null, tb);
      r.forEach(function(v, i){ h('td', numeric && numeric[i] ? 'num' : null, v, row); });
    });
    return det;
  }

  // --- cuanto trabajo responde a cada reto ------------------------------------
  // Una celda del mismo tamaño por hoja del plan, agrupadas por nivel 1 y en el
  // orden del plan (cada reto siempre en el mismo lugar), con un punto por
  // unidad vinculada: lleno = relacion clara, hueco = tangencial. Una celda
  // punteada es un reto sin ninguna relacion clara.
  //   groups: [{key, label, cells: [{id, label, n2, n1, dots: [{id, g, t}]}]}]
  // Cada grupo (nivel 1 del plan) se contrae y expande desde su encabezado; el
  // estado se recuerda entre renders (por plan) y el grupo del reto elegido
  // siempre se abre.
  //   o: {selected, onCell(id), onDot(id), maxDots, nouns, leaves, stateKey}
  var GRID_CLOSED = {};
  function dotGrid(box, groups, o){
    var max = o.maxDots || 120;
    var bar = h('div', 'dg-bar', null, box);
    var legend = h('div', 'viz-legend', null, bar);
    [['dot g2', 'relación clara'], ['dot g1', 'tangencial'], ['dcell-empty-sw', 'ninguna relación clara']]
      .forEach(function(x){
        var it = h('span', 'it', null, legend);
        h('i', x[0], null, it); h('span', null, x[1], it);
      });
    var grid = h('div', 'dgrid', null, box);
    var blocks = [];
    function setOpen(b, open){
      GRID_CLOSED[b.key] = !open;
      b.el.classList.toggle('closed', !open);
      b.btn.setAttribute('aria-expanded', String(open));
    }
    var tools = h('div', 'dg-tools', null, bar);
    [['Expandir todo', true], ['Contraer todo', false]].forEach(function(x){
      var b = h('button', 'linkish', x[0], tools); b.type = 'button';
      b.addEventListener('click', function(){ blocks.forEach(function(bl){ setOpen(bl, x[1]); }); });
    });
    groups.forEach(function(g, gi){
      var key = (o.stateKey || '') + '|' + g.key;
      var blk = h('div', 'dgroup', null, grid);
      var btn = h('button', 'dg-head', null, blk);
      btn.type = 'button';
      h('span', 'dg-chev', null, btn).setAttribute('aria-hidden', 'true');
      var tt = h('span', 'dg-title', null, btn);
      h('h4', null, g.label, tt);
      var empty = g.cells.filter(function(c){ return !c.n2; }).length;
      h('span', 'cg-sum', g.cells.length + ' ' + o.leaves + ' · ' + empty + ' sin ' + o.nouns +
        ' con relación clara', tt);
      var cells = h('div', 'dcells', null, blk);
      cells.id = 'dg-' + gi;
      btn.setAttribute('aria-controls', cells.id);
      var b = {key: key, el: blk, btn: btn};
      blocks.push(b);
      var hasSel = g.cells.some(function(c){ return c.id === o.selected; });
      setOpen(b, hasSel || !GRID_CLOSED[key]);
      btn.addEventListener('click', function(){ setOpen(b, blk.classList.contains('closed')); });
      g.cells.forEach(function(c){
        var cell = h('div', 'dcell' + (c.n2 ? '' : ' empty') + (c.id === o.selected ? ' sel' : ''), null, cells);
        var head = h('button', 'dc-h', null, cell);
        head.type = 'button';
        head.setAttribute('aria-pressed', String(c.id === o.selected));
        h('span', 'dc-l', c.label, head);
        var ct = h('span', 'dc-n', null, head);
        h('b', 'num', String(c.n2), ct);
        h('span', null, ' clara' + (c.n2 === 1 ? '' : 's') + (c.n1 ? ' · ' + c.n1 + ' tang.' : ''), ct);
        head.setAttribute('aria-label', c.label + ': ' + c.n2 + ' ' + o.nouns + ' con relación clara, ' +
          c.n1 + ' tangenciales');
        if (o.onCell) head.addEventListener('click', function(){ hideTip(); o.onCell(c.id); });
        var dots = h('div', 'dc-dots', null, cell);
        dots.setAttribute('aria-hidden', 'true');
        c.dots.slice(0, max).forEach(function(d){
          var i = h('i', 'dot g' + d.g, null, dots);
          i.dataset.u = d.id;
        });
        if (c.dots.length > max) h('span', 'dc-more', '+' + (c.dots.length - max), dots);
        var byId = {};
        c.dots.forEach(function(d){ byId[d.id] = d; });
        dots.addEventListener('pointermove', function(ev){
          var d = ev.target.dataset && byId[ev.target.dataset.u];
          if (d) showTip([d.g === 2 ? 'Relación clara' : 'Tangencial', d.t, c.label], ev.clientX, ev.clientY);
          else hideTip();
        });
        dots.addEventListener('pointerleave', hideTip);
        if (o.onDot) dots.addEventListener('click', function(ev){
          var d = ev.target.dataset && byId[ev.target.dataset.u];
          if (d){ hideTip(); o.onDot(d.id, c.id); }
        });
      });
    });
  }

  // --- mapa de la investigacion con retos encima ----------------------------------
  // Fondo fijo: areas (envolventes, sin nombre hasta pasar el puntero) y un punto
  // por unidad; encima, un marcador por reto de cada capa (plan). Se navega como
  // un mapa (rueda, pellizco, doble clic, arrastrar, botones) y cada capa se
  // muestra u oculta desde la leyenda. Vista y capas visibles persisten entre
  // renders (elegir un reto vuelve a dibujar la pagina).
  //   o: {sectors: [{id, name, n, hull, cx, cy}],
  //       units: [{x, y, cls}]   cls: 'bg' (resto) | 'hi' (universo elegido) | 'lk' (responde al reto elegido)
  //       layers: [{label, marks: [{x, y, far, sel, lines, onClick}]}],
  //       hiLabel, lkLabel, sectorLines(sector) -> [lineas del recuadro], aria}
  var SHAPES = ['diamond', 'square', 'triangle', 'circle'];
  // Marcador centrado en 0,0 (se ubica con transform para no escalar al acercar).
  function mark(shape, x, y, r, parent){
    if (shape === 'square') return s('rect', {x: x - r * .9, y: y - r * .9, width: r * 1.8, height: r * 1.8}, parent);
    if (shape === 'diamond') return s('path', {d: 'M' + x + ',' + (y - r * 1.3) + 'L' + (x + r * 1.3) + ',' + y +
      'L' + x + ',' + (y + r * 1.3) + 'L' + (x - r * 1.3) + ',' + y + 'Z'}, parent);
    if (shape === 'triangle') return s('path', {d: 'M' + x + ',' + (y - r * 1.3) + 'L' + (x + r * 1.2) + ',' +
      (y + r * .9) + 'L' + (x - r * 1.2) + ',' + (y + r * .9) + 'Z'}, parent);
    return s('circle', {cx: x, cy: y, r: r}, parent);
  }
  var MAP_W = 1000, MAP_MAXZOOM = 12;
  var MAPVIEW = {x: 0, y: 0, w: Infinity, fit: true, off: {}};   // w = Infinity: todo el mapa
  var UNIT_R = {bg: 2.4, hi: 3.4, lk: 4.8};

  function scatterMap(box, o){
    var W = MAP_W, PAD = 40, SC = W - 2 * PAD, V = MAPVIEW;
    function X(v){ return +(PAD + v * SC).toFixed(1); }
    var hasLk = o.units.some(function(u){ return u.cls === 'lk'; });
    var hasSel = o.layers.some(function(l){ return l.marks.some(function(m){ return m.sel; }); });

    // --- leyenda que es a la vez el control de capas
    var legend = h('div', 'viz-legend map-toggles', null, box);
    var svg;
    function toggle(key, label, swatch){
      var it = h('label', 'it tog', null, legend);
      var cb = h('input', null, null, it);
      cb.type = 'checkbox'; cb.checked = !V.off[key];
      var sw = s('svg', {width: 14, height: 14, viewBox: '0 0 14 14', 'class': 'rmap sw', 'aria-hidden': 'true'}, it);
      swatch(sw);
      h('span', null, label, it);
      cb.addEventListener('change', function(){
        V.off[key] = !cb.checked;
        svg.classList.toggle('off-' + key, V.off[key]);
        hideTip(); updReset();
      });
    }
    // En la leyenda los puntos van algo mas grandes que en el mapa, para que se vean.
    function dotSw(cls){ return function(sw){ s('circle', {cx: 7, cy: 7, r: Math.max(3.8, UNIT_R[cls]), 'class': 'u ' + cls}, sw); }; }
    if (hasLk) toggle('lk', o.lkLabel || 'Vinculadas al reto elegido', dotSw('lk'));
    if (o.hiLabel) toggle('hi', o.hiLabel, dotSw('hi'));
    o.layers.forEach(function(l, k){
      toggle('mk' + k, l.label, function(sw){ mark(SHAPES[k % 4], 7, 7, 4.3, sw).setAttribute('class', 'mk l' + k); });
    });
    toggle('bg', o.bgLabel || 'Resto de la investigación', dotSw('bg'));
    toggle('sec', 'Áreas temáticas', function(sw){
      s('rect', {x: 1.5, y: 2.5, width: 11, height: 9, rx: 2, 'class': 'sec on'}, sw);
    });

    // --- lienzo
    var wrap = h('div', 'rmap-wrap', null, box);
    svg = s('svg', {'class': 'rmap', role: 'img', 'aria-label': o.aria}, wrap);
    Object.keys(V.off).forEach(function(k){ if (V.off[k]) svg.classList.add('off-' + k); });
    if (hasLk) svg.classList.add('has-lk');
    if (hasSel) svg.classList.add('has-sel');

    var gs = s('g', {'class': 'secs'}, svg);
    var gu = s('g', {'class': 'units'}, svg);
    // Velo que atenua todo lo que queda fuera del area bajo el puntero (va sobre
    // puntos y retos; se reordena al final del dibujo).
    var dim = s('path', {'class': 'sec-dim', 'fill-rule': 'evenodd'}, svg);
    var gl = s('g', {'class': 'sec-labels'}, svg);
    var labels = [], dots = [], marks = [];

    o.sectors.forEach(function(sec){
      var poly = s('polygon', {points: sec.hull.map(function(p){ return X(p[0]) + ',' + X(p[1]); }).join(' '),
                               'class': 'sec'}, gs);
      var t = s('text', {x: X(sec.cx), y: X(sec.cy), 'class': 'sec-l', 'text-anchor': 'middle',
                         'dominant-baseline': 'middle'}, gl);
      t.textContent = sec.name;
      labels.push(t);
      poly.addEventListener('pointerenter', function(){
        poly.classList.add('on'); t.classList.add('on');
        dim.setAttribute('d', 'M-9000,-9000H10000V10000H-9000Z M' + poly.getAttribute('points').replace(/ /g, 'L') + 'Z');
        svg.classList.add('sec-hover');
        // El nombre va en el centro del area, pero sin salirse de lo visible.
        t.setAttribute('x', X(sec.cx)); t.setAttribute('y', X(sec.cy));
        var bb = t.getBBox(), m = 8 / ppu(), dx = 0, dy = 0, vw = viewW();
        if (bb.x < V.x + m) dx = V.x + m - bb.x;
        else if (bb.x + bb.width > V.x + vw - m) dx = V.x + vw - m - bb.x - bb.width;
        if (bb.y < V.y + m) dy = V.y + m - bb.y;
        else if (bb.y + bb.height > V.y + V.w - m) dy = V.y + V.w - m - bb.y - bb.height;
        t.setAttribute('x', X(sec.cx) + dx); t.setAttribute('y', X(sec.cy) + dy);
      });
      poly.addEventListener('pointerleave', function(){
        poly.classList.remove('on'); t.classList.remove('on'); svg.classList.remove('sec-hover'); hideTip();
      });
      poly.addEventListener('pointermove', function(ev){
        if (drag.moved) return;
        if (o.sectorLines) showTip(o.sectorLines(sec), ev.clientX, ev.clientY);
      });
    });
    // Resto primero, el universo elegido encima y las vinculadas al final.
    ['bg', 'hi', 'lk'].forEach(function(cls){
      o.units.forEach(function(u){
        if (u.cls !== cls) return;
        dots.push({el: s('circle', {cx: X(u.x), cy: X(u.y), 'class': 'u ' + cls}, gu), r: UNIT_R[cls]});
      });
    });
    o.layers.forEach(function(l, k){
      var g = s('g', {'class': 'marks l' + k}, svg);
      l.marks.slice().sort(function(a, b){ return (a.sel ? 1 : 0) - (b.sel ? 1 : 0); }).forEach(function(m){
        var mg = s('g', {'class': 'mk-g' + (m.sel ? ' sel' : ''), tabindex: '0', role: 'button',
                         'aria-label': m.lines.filter(Boolean).join('. ')}, g);
        s('circle', {cx: 0, cy: 0, r: 14, 'class': 'hit'}, mg);   // area de toque >= 24 px
        mark(SHAPES[k % 4], 0, 0, m.sel ? 9.5 : 6.5, mg)
          .setAttribute('class', 'mk l' + k + (m.far ? ' far' : ''));
        bindTip(mg, function(){ return m.lines; });
        activate(mg, m.onClick ? function(){ if (!drag.moved){ hideTip(); m.onClick(); } } : null);
        marks.push({el: mg, x: X(m.x), y: X(m.y)});
      });
    });

    svg.appendChild(dim); svg.appendChild(gl);   // velo y nombres sobre los retos

    // --- controles
    var tools = h('div', 'map-tools', null, wrap);
    function tool(txt, label, fn){
      var b = h('button', null, txt, tools);
      b.type = 'button'; b.title = label; b.setAttribute('aria-label', label);
      b.addEventListener('click', fn);
      return b;
    }
    var bIn = tool('+', 'Acercar', function(){ zoomAt(1.6, V.x + viewW() / 2, V.y + V.w / 2); });
    var bOut = tool('−', 'Alejar', function(){ zoomAt(1 / 1.6, V.x + viewW() / 2, V.y + V.w / 2); });
    // Restablecer: el mapa como al abrir la pagina (todo a la vista, todas las
    // capas y, si atlas.js lo pide con onReset, sin reto elegido).
    var bReset = tool('Restablecer', 'Restablecer el mapa', function(){
      hideTip();
      V.fit = true; V.off = {};
      if (o.onReset && (hasSel || hasLk)) return o.onReset();   // vuelve a dibujar con la vista ya reiniciada
      Array.prototype.slice.call(svg.classList).forEach(function(c){ if (c.indexOf('off-') === 0) svg.classList.remove(c); });
      legend.querySelectorAll('input[type=checkbox]').forEach(function(cb){ cb.checked = true; });
      clamp(); apply();
    });
    bReset.classList.add('txt');
    function updReset(){
      var anyOff = Object.keys(V.off).some(function(k){ return V.off[k]; });
      bReset.disabled = V.fit && !anyOff && !hasSel && !hasLk;
    }

    // --- vista. El lienzo ocupa todo el ancho y su alto lo fija el CSS; el
    // viewBox toma esa misma proporcion. V.w es el ALTO visible en unidades del
    // mapa (0..W) y el ancho sale de la proporcion del lienzo. Con todo el mapa a
    // la vista sobra espacio a los lados (o arriba y abajo) y el mapa va centrado.
    // Marcadores y nombres mantienen su tamaño en pantalla; los puntos crecen un
    // poco al acercar.
    function aspect(){ var r = svg.getBoundingClientRect(); return r.width && r.height ? r.width / r.height : 1; }
    function viewW(){ return V.w * aspect(); }
    function fullH(){ return Math.max(W, W / aspect()); }          // alto que muestra todo el mapa
    function ppu(){ var r = svg.getBoundingClientRect(); return (r.height || 1) / V.w; }   // px por unidad
    var PX = .86;   // tamaños pensados para 1 unidad = 0.86 px (el mapa de 860 px de antes)
    function apply(){
      var vw = viewW(), u = ppu(), zoom = fullH() / V.w;
      svg.setAttribute('viewBox', V.x.toFixed(2) + ' ' + V.y.toFixed(2) + ' ' + vw.toFixed(2) + ' ' + V.w.toFixed(2));
      var dotPx = PX * Math.pow(zoom, .3);
      dots.forEach(function(d){ d.el.setAttribute('r', (d.r * dotPx / u).toFixed(2)); });
      marks.forEach(function(m){ m.el.setAttribute('transform', 'translate(' + m.x + ',' + m.y + ') scale(' + (PX / u).toFixed(4) + ')'); });
      labels.forEach(function(t){ t.setAttribute('font-size', (17 * PX / u).toFixed(2)); });
      bIn.disabled = zoom >= MAP_MAXZOOM - 1e-6;
      bOut.disabled = zoom <= 1 + 1e-6;
      updReset();
      svg.classList.toggle('zoomed', zoom > 1 + 1e-6);
    }
    function clampAxis(pos, span){ return span >= W ? (W - span) / 2 : Math.min(W - span, Math.max(0, pos)); }
    function clamp(){
      var full = fullH();
      // Con el mapa entero a la vista, sigue entero aunque cambie el tamaño del lienzo.
      if (V.fit) V.w = full;
      V.w = Math.min(full, Math.max(full / MAP_MAXZOOM, V.w));
      V.fit = V.w >= full - 1e-6;
      V.x = clampAxis(V.x, viewW());
      V.y = clampAxis(V.y, V.w);
    }
    function zoomAt(f, px, py){
      var full = fullH(), nw = Math.min(full, Math.max(full / MAP_MAXZOOM, V.w / f)), r = nw / V.w;
      V.x = px - (px - V.x) * r;
      V.y = py - (py - V.y) * r;
      V.w = nw; V.fit = false; clamp(); apply();
    }
    function toView(cx, cy){
      var r = svg.getBoundingClientRect();
      return [V.x + (cx - r.left) / r.width * viewW(), V.y + (cy - r.top) / r.height * V.w];
    }
    if (window.ResizeObserver) new ResizeObserver(function(){ clamp(); apply(); }).observe(svg);
    svg.addEventListener('wheel', function(ev){
      ev.preventDefault(); hideTip();
      var p = toView(ev.clientX, ev.clientY);
      zoomAt(Math.exp(-ev.deltaY * (ev.deltaMode === 1 ? 0.05 : 0.0015)), p[0], p[1]);
    }, {passive: false});
    svg.addEventListener('dblclick', function(ev){
      if (ev.target.closest && ev.target.closest('.mk-g')) return;
      var p = toView(ev.clientX, ev.clientY);
      zoomAt(ev.shiftKey ? 1 / 2 : 2, p[0], p[1]);
    });

    // Arrastrar mueve el mapa; dos dedos acercan. Un arrastre corto sigue
    // siendo un clic (un reto se puede elegir aunque la mano tiemble).
    var drag = {ptrs: {}, moved: false, dist: 0};
    svg.addEventListener('pointerdown', function(ev){
      if (ev.button !== 0) return;
      if (ev.target.closest && ev.target.closest('.mk-g') && ev.pointerType === 'mouse') return;
      drag.ptrs[ev.pointerId] = {x: ev.clientX, y: ev.clientY};
      drag.moved = false; drag.dist = 0;
    });
    svg.addEventListener('pointermove', function(ev){
      var p = drag.ptrs[ev.pointerId];
      if (!p) return;
      var ids = Object.keys(drag.ptrs), r = svg.getBoundingClientRect();
      if (ids.length === 1){
        var dx = ev.clientX - p.x, dy = ev.clientY - p.y;
        drag.dist += Math.abs(dx) + Math.abs(dy);
        if (drag.dist > 4 && !drag.moved){
          drag.moved = true; svg.classList.add('dragging'); hideTip();
          try { svg.setPointerCapture(ev.pointerId); } catch (e) {}
        }
        if (drag.moved){ V.x -= dx / r.width * viewW(); V.y -= dy / r.height * V.w; clamp(); apply(); }
      } else if (ids.length === 2){
        var q = drag.ptrs[ids[0] === String(ev.pointerId) ? ids[1] : ids[0]];
        var before = Math.hypot(p.x - q.x, p.y - q.y), after = Math.hypot(ev.clientX - q.x, ev.clientY - q.y);
        drag.moved = true; hideTip();
        if (before > 0){ var c = toView((ev.clientX + q.x) / 2, (ev.clientY + q.y) / 2); zoomAt(after / before, c[0], c[1]); }
      }
      p.x = ev.clientX; p.y = ev.clientY;
    });
    function up(ev){
      delete drag.ptrs[ev.pointerId];
      if (!Object.keys(drag.ptrs).length){
        svg.classList.remove('dragging');
        // el clic que cierra un arrastre no debe elegir un reto
        setTimeout(function(){ drag.moved = false; }, 0);
      }
    }
    svg.addEventListener('pointerup', up);
    svg.addEventListener('pointercancel', up);
    svg.addEventListener('pointerleave', function(ev){ if (ev.pointerType === 'mouse') up(ev); });

    clamp(); apply();
  }

  window.AtlasCharts = {dotGrid: dotGrid, scatterMap: scatterMap, tableView: tableView,
                        hideTip: hideTip, clip: clip};
})();
