/* Command Center · núcleo do HUD: DOM seguro, API, polling, modal, toast, abas, alerta vermelho.
   Regra: NENHUM dado vindo da rede entra via innerHTML (sempre textContent) e NENHUM número é inventado:
   sem dado => "—" e estados honestos (OFFLINE / STANDBY / AGUARDANDO CONFIGURAÇÃO). */
(function () {
  'use strict';
  const SVGNS = 'http://www.w3.org/2000/svg';
  const SVGTAGS = new Set(['svg', 'path', 'circle', 'rect', 'line', 'g', 'polyline']);
  const CC = (window.CC = { tabs: {}, order: [], pollers: [], guest: false, cfg: null, linkOk: null });

  const $ = (s, r = document) => r.querySelector(s);
  function h(tag, attrs, ...kids) {
    const el = SVGTAGS.has(tag) ? document.createElementNS(SVGNS, tag) : document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (k === 'text') el.textContent = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat(3)) if (c != null && c !== false) el.append(c.nodeType ? c : String(c));
    return el;
  }
  const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
  const dash = '—';
  const num = (v, d = 0) => (typeof v === 'number' && isFinite(v) ? v.toFixed(d) : dash);
  const fmt = {
    bytes(n) { if (typeof n !== 'number') return dash; const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return n.toFixed(n < 10 && i ? 1 : 0) + ' ' + u[i]; },
    bps(n) { if (typeof n !== 'number') return dash; const u = ['B/s', 'KB/s', 'MB/s', 'GB/s']; let i = 0; while (n >= 1000 && i < 3) { n /= 1000; i++; } return n.toFixed(n < 10 && i ? 1 : 0) + ' ' + u[i]; },
    dur(s) { if (typeof s !== 'number' || s < 0) return dash; const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return d ? `${d}d ${hh}h ${m}min` : hh ? `${hh}h ${String(m).padStart(2, '0')}min` : `${m}min ${Math.floor(s % 60)}s`; },
    clock(ts) { return typeof ts === 'number' ? new Date(ts * 1000).toLocaleTimeString('pt-BR') : dash; },
  };
  Object.assign(CC, { $, h, clear, num, fmt, dash });

  // ---------------------------------------------------------------- armazenamento (com try/catch)
  const store = {
    get(k, d = '') { try { return localStorage.getItem(k) ?? d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* navegação privada */ } },
  };
  CC.store = store;

  // ---------------------------------------------------------------- API
  let guestToken = '';
  CC.api = async function api(method, path, body, opt = {}) {
    const base = (store.get('cc.base') || '').replace(/\/+$/, '');
    const token = guestToken || store.get('cc.token');
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), opt.timeout || 12000);
    const headers = { Authorization: 'Bearer ' + token };
    let payload;
    if (body instanceof FormData) payload = body;
    else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
    try {
      const r = await fetch(base + path, { method, headers, body: payload, signal: ctl.signal, cache: 'no-store' });
      if (opt.blob && r.ok) { CC.setLink(true); return { ok: true, status: r.status, blob: await r.blob() }; }
      let data = {};
      try { data = await r.json(); } catch (e) { /* corpo vazio */ }
      CC.setLink(true);
      if (r.status === 401) CC.setLink(false, 'TOKEN');
      return { ok: r.ok, status: r.status, data };
    } catch (e) {
      CC.setLink(false, 'SEM LINK');
      return { ok: false, status: 0, data: { erro: e.name === 'AbortError' ? 'tempo esgotado' : 'Pi inacessível' } };
    } finally { clearTimeout(t); }
  };
  CC.get = (p, o) => CC.api('GET', p, undefined, o);
  CC.post = (p, b, o) => CC.api('POST', p, b === undefined ? {} : b, o);
  CC.del = (p) => CC.api('DELETE', p);
  CC.setLink = function (ok, label) {
    const b = $('#b-link'); if (!b) return;
    CC.linkOk = ok;
    b.textContent = ok ? 'LINK OK' : (label || 'SEM LINK');
    b.classList.toggle('bad', !ok);
  };
  CC.err = (res) => (res.data && (res.data.erro || res.data.detalhe)) || 'falha';

  // ---------------------------------------------------------------- UI helpers
  const STATE = { ONLINE: 'ok', ON: 'ok', OK: 'ok', REPOUSO: 'warn', STANDBY: 'mute', OFFLINE: 'bad', OFF: 'mute', CONFIGURADO: 'mute', 'AGUARDANDO CONFIGURAÇÃO': 'wait' };
  CC.badge = (s) => h('span', { class: 'badge ' + (STATE[s] || 'mute'), text: s || dash });
  CC.waiting = (s) => s === 'AGUARDANDO CONFIGURAÇÃO';
  CC.empty = (title, msg) => h('div', { class: 'empty' }, h('b', { text: title }), msg || '');

  CC.toast = function (msg, kind = '') {
    const t = h('div', { class: 'toast ' + kind, text: msg });
    $('#toasts').append(t);
    setTimeout(() => t.remove(), kind === 'bad' ? 6500 : 3800);
  };
  CC.confirm = function ({ title, text, label = 'Confirmar', danger = false }) {
    const d = $('#dlg-confirm');
    $('#cf-title').textContent = title; $('#cf-text').textContent = text;
    const ok = $('#cf-ok'); ok.textContent = label; ok.classList.toggle('danger', danger); ok.classList.toggle('primary', !danger);
    return new Promise((res) => { d.addEventListener('close', () => res(d.returnValue === 'yes'), { once: true }); d.returnValue = 'no'; d.showModal(); });
  };
  /** Executa uma ação de botão: bloqueia duplo-toque, mostra toast com o resultado REAL devolvido pela Pi. */
  CC.act = async function (btn, fn, okMsg) {
    if (btn) btn.classList.add('busy');
    try {
      const r = await fn();
      const d = r.data || {};
      const waiting = d.estado === 'AGUARDANDO CONFIGURAÇÃO';
      if (r.ok && d.ok !== false) CC.toast(d.detalhe || okMsg || 'ok', 'ok');
      else CC.toast((waiting ? 'AGUARDANDO CONFIGURAÇÃO — ' : '') + CC.err(r), 'bad');
      return r;
    } finally { if (btn) btn.classList.remove('busy'); }
  };

  CC.ring = function (label) {
    const R = 42, C = 2 * Math.PI * R;
    const fg = h('circle', { class: 'fg', cx: 50, cy: 50, r: R, 'stroke-dasharray': C, 'stroke-dashoffset': C });
    const v = h('div', { class: 'v', text: dash });
    const root = h('div', { class: 'gauge' }, h('svg', { viewBox: '0 0 100 100' }, h('circle', { class: 'tr', cx: 50, cy: 50, r: R }), fg), h('div', { class: 't' }, v, h('div', { class: 'l', text: label })));
    root.set = (pct, text, level) => {
      const p = typeof pct === 'number' ? Math.max(0, Math.min(100, pct)) : 0;
      fg.setAttribute('stroke-dashoffset', C * (1 - p / 100));
      v.textContent = text == null ? dash : text;
      root.className = 'gauge' + (level ? ' ' + level : '');
    };
    return root;
  };
  CC.bar = (cls = '') => { const i = h('i'); const b = h('div', { class: 'bar ' + cls }, i); b.set = (p, lvl) => { i.style.width = (typeof p === 'number' ? Math.max(0, Math.min(100, p)) : 0) + '%'; b.className = 'bar ' + cls + (lvl ? ' ' + lvl : ''); }; return b; };

  // ---------------------------------------------------------------- abas e polling
  const ICONS = {
    hud: 'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M12 7v5l3 2',
    devices: 'M4 5h16v10H4zM8 19h8M12 15v4',
    printer: 'M6 9V3h12v6M6 18H4v-7h16v7h-2M7 14h10v7H7z',
    net: 'M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 20h.01',
    drop: 'M12 3v12M7 10l5 5 5-5M4 20h16',
    cams: 'M3 7h11v10H3zM14 11l7-4v10l-7-4',
    sec: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  };
  CC.registerTab = function (id, label, mod) {
    CC.tabs[id] = Object.assign({ id, label, built: false }, mod); CC.order.push(id);
  };
  CC.poll = (name, fn, ms, tabs) => CC.pollers.push({ name, fn, ms, tabs, last: 0, busy: false });
  CC.current = null;
  CC.show = function (id) {
    const t = CC.tabs[id]; if (!t || (CC.guest && id !== 'drop')) return;
    if (!t.built) { t.root = $('#tab-' + id); t.build(t.root); t.built = true; }
    for (const k of CC.order) { $('#tab-' + k).classList.toggle('on', k === id); $('#nb-' + k).classList.toggle('on', k === id); }
    CC.current = id; store.set('cc.tab', id);
    if (t.onshow) t.onshow();
    CC.tick(true);
  };
  CC.tick = function (force) {
    if (document.hidden) return;
    const now = Date.now();
    for (const p of CC.pollers) {
      if (p.busy || (p.tabs && !p.tabs.includes(CC.current))) continue;
      if (CC.guest && !(p.tabs && p.tabs.includes('drop'))) continue;      // convidado só fala com a Dropzone
      if (!force && now - p.last < p.ms) continue;
      if (force && now - p.last < 700) continue;
      p.busy = true; p.last = now;
      Promise.resolve().then(p.fn).catch((e) => console.warn('poll', p.name, e)).finally(() => { p.busy = false; });
    }
  };

  CC.buildShell = function () {
    const nav = $('#nav'), main = $('#main');
    nav.append(h('div', { class: 'reactor', 'aria-hidden': 'true' }));
    for (const id of CC.order) {
      const t = CC.tabs[id];
      nav.append(h('button', { class: 'nb', id: 'nb-' + id, type: 'button', onclick: () => CC.show(id) },
        h('svg', { viewBox: '0 0 24 24' }, h('path', { d: ICONS[id] })), t.label, h('span', { class: 'dot' })));
      main.append(h('section', { class: 'tab', id: 'tab-' + id, 'aria-label': t.label }));
    }
    nav.append(h('div', { class: 'sp' }));
  };

  // ---------------------------------------------------------------- alerta vermelho (global)
  CC.setAlert = function (n) {
    const on = n > 0;
    document.documentElement.dataset.alert = on ? 'true' : 'false';
    const b = $('#b-alert'); b.classList.toggle('show', on); b.textContent = `⚠ ALERTA · ${n}`;
    const nb = $('#nb-sec'); if (nb) nb.classList.toggle('alerting', on);
    document.title = (on ? '⚠ ' : '') + 'Command Center';
  };

  // ---------------------------------------------------------------- relógio
  CC.startClock = function () {
    const D = ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado'];
    const c = $('#clock'), d = $('#date');
    const upd = () => { const n = new Date(); c.firstChild.nodeValue = n.toLocaleTimeString('pt-BR'); d.textContent = `${D[n.getDay()]}, ${n.toLocaleDateString('pt-BR', { day: '2-digit', month: 'long' })}`; };
    upd(); setInterval(upd, 1000);
  };

  // ---------------------------------------------------------------- configurações
  CC.guestToken = (t) => { guestToken = t; CC.guest = true; };
  CC.openSettings = function () {
    const d = $('#dlg-settings');
    $('#st-base').value = store.get('cc.base'); $('#st-token').value = store.get('cc.token');
    $('#st-lite').checked = store.get('cc.lite') === '1'; $('#st-wake').checked = store.get('cc.wake') === '1';
    d.addEventListener('close', () => {
      if (d.returnValue !== 'yes') return;
      store.set('cc.base', $('#st-base').value.trim()); store.set('cc.token', $('#st-token').value.trim());
      store.set('cc.lite', $('#st-lite').checked ? '1' : '0'); store.set('cc.wake', $('#st-wake').checked ? '1' : '0');
      CC.applyPrefs(); CC.tick(true); CC.loadConfig();
    }, { once: true });
    d.returnValue = 'no'; d.showModal();
  };
  let wakeLock = null;
  CC.applyPrefs = async function () {
    document.documentElement.classList.toggle('lite', store.get('cc.lite') === '1');
    try {
      if (store.get('cc.wake') === '1' && 'wakeLock' in navigator && !wakeLock) {
        wakeLock = await navigator.wakeLock.request('screen'); wakeLock.addEventListener('release', () => { wakeLock = null; });
      } else if (store.get('cc.wake') !== '1' && wakeLock) { await wakeLock.release(); wakeLock = null; }
    } catch (e) { /* sem suporte/permissão */ }
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { CC.applyPrefs(); CC.tick(true); } });

  CC.loadConfig = async function () {
    if (CC.guest) return;
    const r = await CC.get('/api/config');
    if (r.ok) { CC.cfg = r.data; CC.cfgListeners.forEach((f) => f(r.data)); }
    return r;
  };
  CC.cfgListeners = [];
})();
