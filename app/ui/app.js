'use strict';
// OpenOrbit client UI: servers, the server's saves, play, installed client versions, display settings.
let S = { state: null, server: null, busy: false, error: null, page: 'play' };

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
const fmtN = n => (n == null ? '—' : Number(n).toLocaleString((S.state && S.state.config.lang) || 'fr'));
const fmtDur = sec => { sec = Math.floor(sec || 0); const hh = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60); return hh ? `${hh} h ${m} min` : `${m} min`; };
const crest = c => ['MMO', 'EIC', 'VRU'].includes(c) ? h('img', { class: 'crest', src: `images/company_${c.toLowerCase()}.webp`, alt: c }) : null;

// the sidebar (user request 2026-12-20): In game: Play (this page), then the game's menus of the save being played (menus.py: the
// OpenOrbit panel's pages from the server, shown in the page; usable while a save is played)
const PAGES = [['play', 'Play', '▶'], ['pilot', 'Auto Mode', '🤖'], ['shop', 'Shop', '🛒'], ['hangar', 'Hangar', '🚀'], ['skylab', 'Skylab', '⚗'], ['auction', 'Auction', '🔨']];
// Auto Mode: only for a save whose player the server's admin allowed it (the panel's Manage page; the saves list's auto)
const autoOn = () => { const p = S.state && S.state.play, sv = S.server; return !!(p && p.save && sv && (sv.saves.find(x => x.id === p.save) || {}).auto); };
const menusOn = () => !!(S.state && S.state.play.menus && S.state.menus_port);
function go(page) {
  if (page !== 'play' && !menusOn()) return;
  S.page = page;
  const view = document.getElementById('menus');
  if (page === 'play') { view.hidden = true; document.getElementById('app').hidden = false; }
  else {
    const url = `http://127.0.0.1:${S.state.menus_port}/?embed=1&lang=${encodeURIComponent(S.state.config.lang || 'fr')}#${page}`;
    let f = view.querySelector('iframe');
    if (!f) { f = h('iframe', { title: T('Game menus') }); view.append(f); f.src = url; }
    else f.contentWindow.postMessage({ go: page }, '*');           // the page is already there: only its page changes
    view.hidden = false; document.getElementById('app').hidden = true;
  }
  renderSide();
}
// the menus tell which of their pages is shown (their own tabs change it): panel.js REMOTE
window.addEventListener('message', e => { if (e.data && e.data.page && PAGES.some(p => p[0] === e.data.page)) { S.page = e.data.page; renderSide(); } });
function renderSide() {
  const on = menusOn();
  if (!on && S.page !== 'play') {                                    // the game closed: back to Play, the menus' page goes
    S.page = 'play'; const v = document.getElementById('menus'); v.hidden = true; v.replaceChildren(); document.getElementById('app').hidden = false;
  }
  document.getElementById('side').replaceChildren(h('div', { class: 'nav-title' }, T('In game')),
    ...PAGES.filter(([id]) => id !== 'pilot' || autoOn()).map(([id, name, ic]) => h('button', { class: 'nav' + (S.page === id ? ' on' : ''), disabled: id !== 'play' && !on,
      title: id !== 'play' && !on ? T('The game menus open while you play a save.') : null, onclick: () => go(id) },
      h('span', { class: 'ic' }, ic), T(name))));
}

async function login() {
  try { S.state = await api('/api/login', { address: S.server.address }); } catch (e) { S.error = e.message; }
  render();
  const wait = setInterval(async () => {
    await refresh();
    const l = S.state.login[S.server.base];
    if (!l || !l.state) { clearInterval(wait); if (!l) connect(S.server.typed || S.server.address); }
  }, 2000);
}

async function logout() {
  try { S.state = await api('/api/logout', { address: S.server.address }); } catch (e) { S.error = e.message; }
  connect(S.server.typed || S.server.address);
}

async function manage(save, rename) {
  let body = { address: S.server.address, typed: S.server.typed, save: save.id };
  if (rename) {
    const name = prompt(T('New name of the save'), save.name || '');
    if (name === null || !name.trim()) return;
    body.name = name.trim();
  } else if (!confirm(T('Delete the save {0} ({1})? It goes to the server\'s trash: only the server\'s admin can bring it back.', save.name || save.id, save.pilot))) return;
  try { S.server = await api(rename ? '/api/rename' : '/api/delete', body); S.error = null; } catch (e) { S.error = e.message; }
  render();
}

function serverCard() {
  const cfg = S.state.config, sv = S.server;
  const input = h('input', { class: 'addr', id: 'addr', placeholder: T('Server address (IP or domain name, without port)'),
    value: (sv && sv.typed) || cfg.last_server || '', onkeydown: e => { if (e.key === 'Enter') connect(input.value); } });
  const chips = cfg.servers.map(x => h('span', { class: 'chip', onclick: () => { input.value = x.address; connect(x.address); } },
    h('b', null, x.name || x.address),
    h('button', { class: 'x', title: T('Remove'), onclick: e => { e.stopPropagation(); saveCfg({ servers: cfg.servers.filter(y => y.address !== x.address) }); } }, '×')));
  const info = sv ? h('div', { class: 'row', style: 'margin-top:12px' },
    h('b', null, sv.info.name || sv.base), h('span', { class: 'tag' }, sv.base),
    h('span', { class: 'tag ' + (sv.installed ? 'ok' : 'warn') }, sv.installed ? T('Client {0} installed', sv.info.client_version) : T('Client {0} will be downloaded', sv.info.client_version)),
    h('button', { class: 'ghost', onclick: () => connect(sv.typed || sv.address) }, T('Refresh')),
    sv.info.login === 'discord' && sv.user ? h('span', { class: 'row account' }, h('span', { class: 'tag ok' }, T('Signed in with Discord: {0}', sv.user.name)),
      h('button', { class: 'ghost', onclick: logout }, T('Sign out'))) : null) : null;
  const pw = sv && sv.info.password ? h('div', { class: 'row', style: 'margin-top:10px' },
    h('input', { id: 'password', type: 'password', placeholder: T('Server password') })) : null;
  return h('div', { class: 'card server' }, h('h2', null, T('Server')),
    h('div', { class: 'row' }, input, h('button', { onclick: () => connect(input.value), disabled: S.busy }, S.busy ? T('Connecting…') : T('Connect'))),
    chips.length ? h('div', { class: 'row', style: 'margin-top:10px' }, ...chips) : null, info, pw,
    S.error ? h('div', { class: 'err', style: 'margin-top:10px' }, S.error) : null);
}

// ---- the PLAY hero (the panel's look): the chosen save of the server, its pilot and resources, the PLAY button and the game's progress
function selected(sv) {
  const p = S.state.play;
  if (!sv || !sv.saves.length) return null;
  if (p.running && p.save) { const s = sv.saves.find(x => x.id === p.save); if (s) return s; }
  return sv.saves.find(x => x.id === S.sel) || sv.saves[0];
}

function playCol(sv, s) {
  const p = S.state.play, discord = sv && sv.info.login === 'discord';
  const kids = [];
  if (p.running && p.playing) {
    kids.push(h('button', { class: 'play-btn running', disabled: true }, '✓ ', T('IN GAME')),
      h('div', { class: 'play-sub' }, h('button', { class: 'danger', onclick: () => api('/api/stop').then(refresh) }, T('Close the game'))));
  } else if (p.running) {
    const d = p.download, pct = d && d.running && d.total ? Math.floor(100 * d.claimed / d.total) : null;
    kids.push(h('button', { class: 'play-btn busy', disabled: true }, h('span', { class: 'spin' }), T('STARTING')));
    if (p.step) kids.push(h('div', { class: 'small' }, p.step));
    if (pct != null) kids.push(h('div', { class: 'bar' }, h('div', { style: `width:${pct}%` })), h('div', { class: 'small muted' }, `${mb(d.claimed || 0)} / ${mb(d.total || 0)} (${pct} %)`));
    kids.push(h('div', { class: 'play-sub' }, h('button', { class: 'ghost', onclick: () => api('/api/stop').then(refresh) }, T('Stop'))));
  } else if (discord && !sv.user) {
    const l = S.state.login[sv.base];
    kids.push(h('button', { class: 'play-btn discord', disabled: !!(l && l.state), onclick: login }, l && l.state ? T('Waiting for Discord…') : T('Sign in with Discord')),
      h('div', { class: 'small' }, l && l.state ? T('Finish signing in in your browser.') : T('This server shows each player their own saves.')));
    if (l && l.error) kids.push(h('div', { class: 'err small' }, l.error));
  } else {
    kids.push(h('button', { class: 'play-btn', disabled: !s || s.main || s.open, onclick: () => play(s.id) }, '▶ ', T('PLAY')));
    if (s && discord) kids.push(h('div', { class: 'play-sub' },
      h('button', { class: 'ghost', disabled: s.open, onclick: () => manage(s, true) }, T('Rename')),
      h('button', { class: 'ghost danger-text', disabled: s.open, onclick: () => manage(s, false) }, T('Delete'))));
    kids.push(h('div', { class: 'small' }, !sv ? T('Connect to a server first.') : !s ? T('No save to play yet.')
      : s.main ? T('Played on the server') : s.open ? T('This save is already in game.')
      : sv.installed ? T('Client {0} installed', sv.info.client_version) : T('Client {0} will be downloaded', sv.info.client_version)));
  }
  if (p.error && !p.running) kids.push(h('div', { class: 'err small' }, p.error));
  return h('div', { class: 'play-col' }, ...kids);
}

function heroCard() {
  const sv = S.server, s = selected(sv), discord = sv && sv.info.login === 'discord';
  const canCreate = discord && sv.user && sv.info.create > 0 && sv.saves.length < sv.info.create;
  let left;
  if (s) {
    left = h('div', null,
      h('div', { class: 'slot-name' }, (sv.info.name || sv.base) + (s.name && s.name !== s.pilot ? ' · ' + s.name : '')),
      h('div', { class: 'pilot' }, crest(s.company), s.pilot, h('span', { class: 'tag ' + s.company }, s.company), s.clan ? h('span', { class: 'tag' }, '[' + s.clan + ']') : null),
      h('div', { class: 'meta' }, ...[[T('Level'), s.level], [T('Ship'), s.ship_name], [T('Map'), s.map], [T('Play time'), s.play_sec != null ? fmtDur(s.play_sec) : null]]
        .filter(([, v]) => v != null && v !== '').map(([k, v]) => h('span', null, k + ' ', h('b', null, v)))),
      s.credits != null ? h('div', { class: 'stats' }, ...[['cr', T('Credits'), s.credits], ['ur', T('Uridium'), s.uridium], ['hn', T('Honor'), s.honor], ['ep', T('Experience'), s.ep]]
        .map(([c, k, v]) => h('div', { class: 'stat ' + c }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, fmtN(v))))) : null);
  } else {
    const [title, text] = !sv ? [T('Welcome, pilot'), T('Type the address of an OpenOrbit server above and connect.')]
      : discord && !sv.user ? [T('Sign in to play'), T('Sign in with your Discord account: the server then shows your own saves.')]
      : canCreate ? [T('Create your pilot'), T('You have no save on this server yet: create your pilot.')]
      : discord ? [T('No save yet'), T('No save is linked to your Discord account on this server yet: ask its admin.')]
      : [T('No save yet'), T('This server has no save.')];
    left = h('div', { class: 'empty' }, h('img', { src: 'images/empty_save.webp', alt: '' }),
      h('div', null, h('h3', null, title), h('div', { class: 'muted' }, text), canCreate ? h('div', { style: 'margin-top:14px' }, newSaveForm(sv)) : null));
  }
  return h('div', { class: 'hero' }, left, playCol(sv, s));
}

function savesCard() {
  const sv = S.server;
  if (!sv || !sv.saves.length) return null;
  const s = selected(sv), running = S.state.play.running;
  const canCreate = sv.info.login === 'discord' && sv.user && sv.info.create > 0 && sv.saves.length < sv.info.create;
  const items = sv.saves.map(x => h('div', { class: 'save' + (s && x.id === s.id ? ' on' : ''), onclick: () => { if (!running) { S.sel = x.id; render(); } } },
    crest(x.company) || h('span'),
    h('div', null, h('div', { class: 'pilot' }, x.pilot), h('div', { class: 'muted small' }, [T('Level {0}', x.level), x.ship_name, x.name !== x.pilot ? x.name : null].filter(Boolean).join(' · '))),
    x.open ? h('span', { class: 'tag ok' }, T('In game')) : x.main ? h('span', { class: 'tag warn' }, T('Played on the server')) : h('span')));
  if (canCreate) items.push(S.creating ? h('div', { class: 'save new', style: 'cursor:default;text-align:left' }, newSaveForm(sv))
    : h('div', { class: 'save new', onclick: () => { S.creating = true; render(); } }, '+ ' + T('New save')));
  return h('div', { class: 'card' }, h('h2', null, T('Your saves on this server')), h('div', { class: 'saves' }, ...items));
}

const COMPANIES = [[1, 'MMO'], [2, 'EIC'], [3, 'VRU']];
function newSaveForm(sv) {
  const pilot = h('input', { id: 'newpilot', placeholder: T('Pilot name'), maxlength: 20, style: 'max-width:220px' });
  let company = 1;
  const seg = h('div', { class: 'seg' }, ...COMPANIES.map(([id, name]) =>
    h('button', { class: id === company ? 'on' : '', onclick: e => { company = id; seg.querySelectorAll('button').forEach(b => b.classList.toggle('on', b === e.currentTarget)); } }, name)));
  const go = async () => {
    const name = pilot.value.trim();
    if (!name) { pilot.focus(); return; }
    try { S.server = await api('/api/create', { address: sv.address, typed: sv.typed, pilot: name, company }); S.error = null; S.creating = false; }
    catch (e) { S.error = e.message; }
    render();
  };
  return h('div', { class: 'new-save' }, h('div', { class: 'lbl' }, T('New save')),
    h('div', { class: 'row' }, pilot, seg, h('button', { onclick: go }, T('Create'))),
    h('div', { class: 'muted small' }, T('Your pilot name on this server (3 to 20 characters) and your company; the save is linked to your Discord account.')));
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
      h('label', { class: 'f' }, T('Language'), lang),
      // the game logs in by itself (the server's auto_start for the save) and opens again after a crash (play.Play.relaunch)
      check('auto_login', T('Log in automatically'), T('The game goes straight in, without the START button. Needed for the game to come back in by itself after a crash (Auto Mode keeps running on the server).')),
      check('relaunch_after_crash', T('Open the game again after a crash'), T('When the game closes by itself (an error), it opens again on the same save, up to 5 times in 10 minutes.'))));
}

function check(key, name, help) {
  const cfg = S.state.config;
  return h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: !!cfg[key], onchange: e => saveCfg({ [key]: e.target.checked }) }),
    h('span', null, h('b', null, name), h('span', { class: 'muted small' }, help)));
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
  for (const id of ['addr', 'password', 'newpilot']) { const e = document.getElementById(id); if (e) keep[id] = e.value; }
  renderSide();
  const head = h('div', { class: 'page-head' }, h('div', { class: 'eyebrow' }, '// OPENORBIT'), h('h1', null, T('Play')),
    h('p', null, T('Connect to a server, choose your pilot and play.')));
  app.replaceChildren(head, h('div', { class: 'wrap' }, ...[serverCard(), heroCard(), savesCard(), h('div', { class: 'grid2' }, settingsCard(), clientsCard())].filter(Boolean)));
  for (const [id, v] of Object.entries(keep)) { const e = document.getElementById(id); if (e) e.value = v; }
  if (focus) { const e = document.getElementById(focus); if (e) e.focus(); }
}

refresh();
setInterval(() => { if (S.state && S.state.play.running) refresh(); }, 1000);
