'use strict';
// OpenOrbit client UI: servers, the server's saves, play, installed client versions, display settings.
let S = { state: null, server: null, busy: false, error: null };

function T(text, ...args) {
  const m = (S.state && S.state.texts) || {};
  let s = m[text] || text;
  args.forEach((a, i) => { s = s.split('{' + i + '}').join(a); });
  return s;
}

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (k === 'value') e.value = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) e.append(c.nodeType ? c : String(c));
  return e;
}

async function api(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error || ('HTTP ' + r.status));
  return out;
}

async function refresh() {
  try { S.state = await api('/api/state'); } catch (e) { return; }
  render();
}

async function connect(address) {
  S.busy = true; S.error = null; render();
  try { S.server = await api('/api/server', { address }); }
  catch (e) { S.error = e.message; S.server = null; }
  S.busy = false; render();
}

async function play(save) {
  const pw = document.getElementById('password');
  try { S.state = await api('/api/play', { address: S.server.address, typed: S.server.typed, save, password: pw ? pw.value : '' }); S.error = null; }
  catch (e) { S.error = e.message; }
  render();
}

async function saveCfg(values) {
  try { S.state = await api('/api/config', values); } catch (e) { S.error = e.message; }
  render();
}

function mb(n) { return (n / 1048576).toFixed(0) + ' Mo'; }

function statusCard(p) {
  if (!p.running && !p.error) return null;
  const kids = [h('h2', null, p.running ? T('Game') : T('Last attempt'))];
  if (p.step) kids.push(h('div', null, p.step));
  if (p.version) kids.push(h('div', { class: 'muted small' }, T('Game client {0}', p.version)));
  const d = p.download;
  if (p.running && d && d.running) {
    const pct = d.total ? Math.floor(100 * d.claimed / d.total) : 0;
    kids.push(h('div', { class: 'small muted' }, `${mb(d.claimed || 0)} / ${mb(d.total || 0)} (${pct} %)`),
      h('div', { class: 'bar' }, h('div', { style: `width:${pct}%` })));
  }
  if (p.menus && S.state.menus_port) kids.push(h('div', { class: 'row menus', style: 'margin-top:10px' },
    ...GAME_MENUS.map(([id, name]) => h('button', { class: 'ghost', onclick: () => openMenus(id) }, T(name)))));
  if (p.error) kids.push(h('div', { class: 'err' }, p.error));
  if (p.running) kids.push(h('div', { class: 'row', style: 'margin-top:10px' },
    h('button', { class: 'danger', onclick: () => api('/api/stop').then(refresh) }, p.playing ? T('Close the game') : T('Stop'))));
  return h('div', { class: 'card status' + (p.error ? ' error' : '') }, ...kids);
}

// the game's in-game menus of the save being played (menus.py: the OpenOrbit panel's pages from the server), over the client's page
const GAME_MENUS = [['shop', 'Shop'], ['hangar', 'Hangar'], ['skylab', 'Skylab'], ['auction', 'Auction']];
function openMenus(page) {
  const url = `http://127.0.0.1:${S.state.menus_port}/?lang=${encodeURIComponent(S.state.config.lang || 'fr')}#${page}`;
  let o = document.getElementById('menus');
  if (o) { o.querySelector('iframe').src = url; return; }
  o = h('div', { id: 'menus', class: 'menus-overlay' },
    h('div', { class: 'menus-bar' }, h('b', null, T('Game menus')),
      h('button', { class: 'ghost', onclick: () => document.getElementById('menus').remove() }, T('Close'))),
    h('iframe', { src: url, title: T('Game menus') }));
  document.body.append(o);
}

function serverCard() {
  const cfg = S.state.config;
  const input = h('input', { class: 'addr', id: 'addr', placeholder: T('Server address (IP or domain name, without port)'),
    value: (S.server && S.server.address) || cfg.last_server || '', onkeydown: e => { if (e.key === 'Enter') connect(input.value); } });
  const chips = cfg.servers.map(s => h('span', { class: 'chip', onclick: () => { input.value = s.address; connect(s.address); } },
    h('b', null, s.name || s.address),
    h('button', { class: 'x', title: T('Remove'), onclick: e => { e.stopPropagation(); saveCfg({ servers: cfg.servers.filter(x => x.address !== s.address) }); } }, '×')));
  return h('div', { class: 'card' }, h('h2', null, T('Server')),
    h('div', { class: 'row' }, input, h('button', { onclick: () => connect(input.value), disabled: S.busy }, S.busy ? T('Connecting…') : T('Connect'))),
    chips.length ? h('div', { class: 'row', style: 'margin-top:10px' }, ...chips) : null,
    S.error ? h('div', { class: 'err', style: 'margin-top:8px' }, S.error) : null);
}

function savesCard() {
  const sv = S.server;
  if (!sv) return null;
  const running = S.state.play.running;
  const v = sv.info.client_version;
  const head = h('div', { class: 'row' }, h('b', null, sv.info.name || sv.address),
    h('span', { class: 'tag' }, sv.base),
    h('span', { class: 'tag ' + (sv.installed ? 'ok' : 'warn') }, sv.installed ? T('Client {0} installed', v) : T('Client {0} will be downloaded', v)),
    h('button', { class: 'ghost', onclick: () => connect(sv.address) }, T('Refresh')));
  const pw = sv.info.password ? h('div', { class: 'row', style: 'margin-top:10px' },
    h('input', { id: 'password', type: 'password', placeholder: T('Server password') })) : null;
  const list = sv.saves.map(s => h('div', { class: 'save' },
    h('div', { class: 'pilot' }, s.pilot),
    h('div', { class: 'muted small' }, T('Level {0}', s.level) + ' · ' + s.company + (s.name && s.name !== s.id ? ' · ' + s.name : '')),
    h('div', { class: 'row' },
      s.main ? h('span', { class: 'tag warn' }, T('Played on the server')) : null,
      s.open ? h('span', { class: 'tag ok' }, T('In game')) : null),
    h('button', { disabled: running || s.main || s.open, onclick: () => play(s.id) }, T('Play'))));
  return h('div', { class: 'card' }, h('h2', null, T('Saves on the server')), head, pw,
    list.length ? h('div', { class: 'saves' }, ...list) : h('p', { class: 'muted' }, T('This server has no save.')));
}

const WINDOW_MODES = [['windowed', 'Window'], ['borderless', 'Borderless fullscreen'], ['fullscreen', 'Fullscreen']];

function settingsCard() {
  const cfg = S.state.config;
  const mode = h('div', { class: 'seg' }, ...WINDOW_MODES.map(([k, t]) =>
    h('button', { class: cfg.window_mode === k ? 'on' : '', onclick: () => saveCfg({ window_mode: k }) }, T(t))));
  const res = S.state.resolutions.map(([w, hh]) => `${w}x${hh}`);
  const scr = S.state.screen ? `${S.state.screen[0]}x${S.state.screen[1]}` : null;
  if (scr && !res.includes(scr)) res.push(scr);
  const cur = `${cfg.width}x${cfg.height}`;
  const custom = !res.includes(cur);
  const wIn = h('input', { type: 'number', value: cfg.width, style: 'width:90px' });
  const hIn = h('input', { type: 'number', value: cfg.height, style: 'width:90px' });
  const cw = h('div', { class: 'row', style: custom ? '' : 'display:none' }, wIn, '×', hIn,
    h('button', { class: 'ghost', onclick: () => saveCfg({ width: +wIn.value, height: +hIn.value }) }, T('Apply')));
  const sel = h('select', { style: 'width:220px', onchange: e => {
    if (e.target.value === 'custom') { cw.style.display = ''; return; }
    const [w, hh] = e.target.value.split('x').map(Number); saveCfg({ width: w, height: hh });
  } }, ...res.map(x => h('option', { value: x, selected: x === cur }, x + (x === scr ? '  (' + T('screen') + ')' : ''))),
    h('option', { value: 'custom', selected: custom }, T('Custom…')));
  const mon = h('select', { style: 'width:220px', onchange: e => saveCfg({ monitor: +e.target.value }) },
    ...[0, 1, 2, 3, 4].map(i => h('option', { value: i, selected: cfg.monitor === i }, i ? T('Display {0}', i) : T('Default'))));
  const lang = h('select', { style: 'width:220px', onchange: e => saveCfg({ lang: e.target.value }) },
    ...S.state.languages.map(l => h('option', { value: l.code, selected: cfg.lang === l.code }, l.name)));
  return h('div', { class: 'card' }, h('h2', null, T('Settings')),
    h('div', { class: 'stack' },
      h('label', { class: 'f' }, T('Window mode'), mode),
      h('label', { class: 'f' }, T('Resolution'), sel, cw),
      h('label', { class: 'f' }, T('Monitor'), mon),
      h('label', { class: 'f' }, T('Language'), lang)));
}

function clientsCard() {
  const c = S.state.clients;
  return h('div', { class: 'card' }, h('h2', null, T('Installed game clients')),
    c.length ? h('div', { class: 'row' }, ...c.map(x => h('span', { class: 'tag', title: x.route }, x.version)))
      : h('p', { class: 'muted small' }, T('None yet: the version a server needs is downloaded when you play.')));
}

function render() {
  if (!S.state) return;
  document.getElementById('version').textContent = 'v' + S.state.version;
  const app = document.getElementById('app');
  const focus = document.activeElement && document.activeElement.id;
  const keep = {};
  for (const id of ['addr', 'password']) { const e = document.getElementById(id); if (e) keep[id] = e.value; }
  if (!S.state.play.menus) { const o = document.getElementById('menus'); if (o) o.remove(); }   // the game closed
  app.replaceChildren(...[statusCard(S.state.play), serverCard(), savesCard(), h('div', { class: 'grid2' }, settingsCard(), clientsCard())].filter(Boolean));
  for (const [id, v] of Object.entries(keep)) { const e = document.getElementById(id); if (e) e.value = v; }
  if (focus) { const e = document.getElementById(focus); if (e) e.focus(); }
}

refresh();
setInterval(() => { if (S.state && S.state.play.running) refresh(); }, 1000);
