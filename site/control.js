// The Earthfall control room. It reads the same files as the other page and, when the API is
// running, the API itself. Drills use readings made by the real alarm code on broken data.
{
const $ = id => document.getElementById(id);
const HOUR = 36e5, RAD = Math.PI / 180, AU = 149.6, SLOTS = 28;
const LIMIT_LOST = 13 * HOUR;
const still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
const two = n => String(n).padStart(2, '0');
const pct = p => p < .01 ? '<1%' : Math.round(p * 100) + '%';
const plural = (n, one, many) => n === 1 ? `${n} ${one}` : `${n.toLocaleString('en-GB')} ${many}`;
const fmt = options => { const f = new Intl.DateTimeFormat('en-GB', options); return t => f.format(new Date(t)); };
const hms = fmt({hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false});
const hm = fmt({hour: '2-digit', minute: '2-digit', hour12: false});
const dayName = fmt({weekday: 'long', day: 'numeric', month: 'long'});
const leftIn = fmt({day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false}), left = t => leftIn(t).replace(',', '');
const span = ms => { const s = Math.floor(Math.abs(ms) / 1000); return `${two(Math.floor(s / 3600))}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`; };
const json = async path => {
  const r = await fetch(path, {cache: 'no-store'});
  if (!r.ok || !(r.headers.get('content-type') ?? '').includes('json')) throw new Error(`${path}: ${r.status}`);
  return r.json();
};

let room, sky, duel, api, live = false, picked = null, lampOpen = null;
const drillsOn = new Set(), acked = new Set(), recorded = {};
let testRun = '';

/* Log */
let lastDay = '';
function write(at, text, cls = '') {
  const list = $('log'), day = dayName(at), low = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
  if (day !== lastDay) { list.append(el('li', day, 'day')); lastDay = day; }
  const li = el('li', '', cls), t = el('time', hm(at));
  li.append(t, el('span', text)); list.append(li);
  while (list.children.length > 220) list.firstChild.remove();
  if (low || cls) list.scrollTop = list.scrollHeight;
}
const say = (text, cls = 'you') => write(Date.now(), text, cls);

const STARTED = {schedule: 'on schedule', push: 'after a code change', workflow_dispatch: 'by hand'};
function history() {
  const lines = [];
  for (const c of sky.clouds) {
    lines.push([c.launch, `Cloud left the Sun at ${Math.round(c.speed)} km/s`]);
    if (c.nasa) lines.push([c.nasa.finished, c.nasa.arrival ? `NASA's model: cloud of ${left(c.launch)} hits Earth` : `NASA's model: cloud of ${left(c.launch)} misses`]);
  }
  for (const v of room.versions) lines.push([v.made_at, `Model ${v.version} trained, ${v.shipped ? 'passed every check' : 'refused by the checks'}`]);
  for (const r of room.runs) {
    const how = r.trigger ? `, started ${STARTED[r.trigger] ?? r.trigger}` : '';
    lines.push([r.at, `Run finished${how}. ${plural(r.clouds, 'cloud', 'clouds')}, best chance ${pct(r.best)}`]);
    for (const a of r.alarms) lines.push([r.at, `Alarm: ${a}`, 'hot']);
  }
  lines.sort((a, b) => new Date(a[0]) - new Date(b[0])).forEach(l => write(...l));
  $('log').scrollTop = $('log').scrollHeight;
}

/* Clouds */
// Where a cone cuts the plane Earth moves in. Null when it passes above or below.
function reach(c) {
  const slice = Math.cos(c.half_width * RAD) / Math.cos(c.lat * RAD);
  return slice > 1 ? null : Math.acos(slice) / RAD;
}
const flown = (c, now) => (now - new Date(c.launch)) / (new Date(c.expected) - new Date(c.launch));
const inFlight = () => sky.clouds.filter(c => flown(c, Date.now()) < 1.2 || c === picked);

function board() {
  $('boardnote').textContent = plural(sky.clouds.length, 'cloud', 'clouds');
  $('board').replaceChildren(...sky.clouds.map(c => {
    const li = el('li'), b = el('button'), t = el('time');
    b.type = 'button'; c.clock = t; c.button = b;
    b.append(el('b', pct(c.chance_now)), t, el('span', c.nasa ? (c.nasa.arrival ? 'hits' : 'misses') : 'not run yet', c.nasa?.arrival ? 'hit' : ''));
    b.addEventListener('click', () => pick(c, true)); li.append(b);
    return li;
  }));
}
function pick(c, byHand) {
  picked = c;
  for (const x of sky.clouds) x.button.setAttribute('aria-pressed', x === c);
  c.button.scrollIntoView({block: 'nearest'});
  const box = $('target');
  box.replaceChildren(el('strong', pct(c.chance_now)));
  const row = (name, value) => { const p = el('p'), v = el('em', value); p.append(el('span', name), v); box.append(p); return v; };
  row('Left', left(c.launch));
  c.far = row('Gone', '');
  row('Speed', `${Math.round(c.speed)} km/s`);
  row('NASA', c.nasa ? (c.nasa.arrival ? `hits ${left(c.nasa.arrival)}` : 'misses') : 'not run');
  if (byHand) say(`Looking at the cloud of ${left(c.launch)}`);
}
function clocks(now) {
  for (const c of sky.clouds) {
    const wait = new Date(c.expected) - now;
    c.clock.textContent = wait >= 0 ? span(wait) : `late ${span(wait).slice(0, -3)}`;
  }
  if (picked?.far) picked.far.textContent = `${(AU * Math.min(9.99, flown(picked, now))).toFixed(3)}M km`;
}

/* Map */
const map = $('map'), mx = map.getContext('2d');
let W = 0, H = 0, wind = [], hits = [];
function fit(canvas, ctx) {
  const box = canvas.getBoundingClientRect(), d = Math.min(2, devicePixelRatio || 1);
  if (canvas.width !== Math.round(box.width * d) || canvas.height !== Math.round(box.height * d)) {
    canvas.width = Math.round(box.width * d); canvas.height = Math.round(box.height * d);
  }
  ctx.setTransform(d, 0, 0, d, 0, 0);
  return [box.width, box.height];
}
const grain = () => ({a: Math.random() * 360, r: Math.random(), v: .5 + Math.random()});
function drawMap(now, dt) {
  [W, H] = fit(map, mx);
  if (!W) return;
  const phone = W < 480, cx = phone ? W * .62 : W * .54, R = Math.min(H * .43, (W - cx) * .92, cx * .92), cy = H * .47, SUN = R * .1;
  const at = (r, deg) => [cx + r * Math.sin(deg * RAD), cy + r * Math.cos(deg * RAD)];
  mx.clearRect(0, 0, W, H);
  mx.lineWidth = 1; mx.font = '13px Plex, sans-serif'; mx.textBaseline = 'middle';
  for (const part of [.25, .5, .75, 1]) {
    mx.strokeStyle = part === 1 ? '#5a5548' : '#24221d'; mx.beginPath(); mx.arc(cx, cy, R * part, 0, 7); mx.stroke();
    if (phone ? part === .5 : part < 1) { mx.fillStyle = '#6d685b'; mx.textAlign = 'left'; const [x, y] = at(R * part, 118); mx.fillText(`${Math.round(AU * part)}M km`, x + 3, y); }
  }
  for (let d = 0; d < 360; d += 10) {
    const long = d % 30 === 0, [x1, y1] = at(R, d), [x2, y2] = at(R + (long ? 9 : 5), d);
    mx.strokeStyle = long ? '#7b7669' : '#3a372f'; mx.beginPath(); mx.moveTo(x1, y1); mx.lineTo(x2, y2); mx.stroke();
  }
  // The solar wind, always blowing outwards.
  mx.fillStyle = '#E2885D';
  for (const g of wind) {
    g.r += dt * .035 * g.v; if (g.r > 1) Object.assign(g, grain(), {r: .1});
    const [x, y] = at(R * g.r, g.a); mx.globalAlpha = .42 * (1 - g.r); mx.fillRect(x, y, 1.6, 1.6);
  }
  mx.globalAlpha = 1;
  // The line from the Sun to Earth.
  mx.strokeStyle = '#4B473E'; mx.setLineDash([2, 6]); mx.beginPath(); mx.moveTo(...at(SUN, 0)); mx.lineTo(...at(R, 0)); mx.stroke(); mx.setLineDash([]);
  hits = [];
  for (const c of [...inFlight()].reverse()) {
    const part = flown(c, now); if (part > 1.2) continue;
    const far = SUN + (R - SUN) * part, half = reach(c), h = half ?? c.half_width, on = c === picked;
    const from = (90 - c.lon - h) * RAD, to = (90 - c.lon + h) * RAD, colour = on ? '226,136,93' : '239,235,223';
    const strength = on ? 1 : .28 + .6 * c.chance_now, tail = Math.min(far - SUN * .5, R * .2);
    if (half !== null) {
      const g = mx.createRadialGradient(cx, cy, Math.max(0, far - tail), cx, cy, far);
      g.addColorStop(0, `rgba(${colour},0)`); g.addColorStop(1, `rgba(${colour},${.34 * strength})`);
      mx.fillStyle = g; mx.beginPath(); mx.arc(cx, cy, far, from, to); mx.arc(cx, cy, Math.max(0, far - tail), to, from, true); mx.fill();
    } else mx.setLineDash(on ? [4, 4] : [1.5, 6]);
    for (const [w, a] of [[9, .12], [4, .3], [1.8, 1]]) { mx.strokeStyle = `rgba(${colour},${a * strength})`; mx.lineWidth = w; mx.beginPath(); mx.arc(cx, cy, far, from, to); mx.stroke(); if (half === null) break; }
    if (half === null) { mx.lineWidth = on ? 3 : 2; mx.strokeStyle = `rgba(${colour},${strength})`; mx.beginPath(); mx.arc(cx, cy, far, from, to); mx.stroke(); }
    mx.setLineDash([]); hits.push({c, far, half: h, cx, cy});
    if (on) {
      const [x, y] = at(far, c.lon), s = 13 + (still ? 0 : 2 * Math.sin(now / 300)); mx.strokeStyle = '#E2885D'; mx.lineWidth = 1.5;
      for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { mx.beginPath(); mx.moveTo(x + a * s, y + b * (s - 6)); mx.lineTo(x + a * s, y + b * s); mx.lineTo(x + a * (s - 6), y + b * s); mx.stroke(); }
    }
  }
  const glow = mx.createRadialGradient(cx, cy, SUN * .4, cx, cy, SUN * 3.4);
  glow.addColorStop(0, 'rgba(226,136,93,.75)'); glow.addColorStop(.3, 'rgba(226,136,93,.22)'); glow.addColorStop(1, 'rgba(226,136,93,0)');
  mx.fillStyle = glow; mx.beginPath(); mx.arc(cx, cy, SUN * 3.4, 0, 7); mx.fill();
  mx.fillStyle = '#F2A57E'; mx.beginPath(); mx.arc(cx, cy, SUN, 0, 7); mx.fill();
  const [ex, ey] = at(R, 0);
  mx.fillStyle = '#050505'; mx.beginPath(); mx.arc(ex, ey, 10, 0, 7); mx.fill();
  mx.fillStyle = '#EFEBDF'; mx.beginPath(); mx.arc(ex, ey, 6, 0, 7); mx.fill();
  mx.font = '600 15px Plex, sans-serif'; mx.textAlign = 'left'; mx.fillText('Earth', ex + 15, ey + 13);
}
map.addEventListener('click', e => {
  const box = map.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top;
  let best = null, near = 26;
  for (const h of hits) {
    const dx = x - h.cx, dy = y - h.cy, r = Math.hypot(dx, dy); let a = Math.atan2(dx, dy) / RAD - h.c.lon; a = Math.abs((a + 540) % 360 - 180);
    const off = Math.abs(r - h.far) + Math.max(0, a - h.half) * RAD * h.far;
    if (off < near) { near = off; best = h.c; }
  }
  if (best) pick(best, true);
});
map.addEventListener('keydown', e => {
  const step = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[e.key];
  if (!step || !sky) return;
  e.preventDefault(); const n = sky.clouds.length; pick(sky.clouds[(sky.clouds.indexOf(picked) + step + n) % n], true);
});

/* Alarms */
const SHORT = {
  'feed down': 'NASA feed', 'feed silent': 'New records', 'bad data': 'Bad rows', 'unusual distances from the Earth line': 'Aim', 'unusual longitudes': 'Longitude',
  'unusual widths': 'Width', 'unusual speeds': 'Speed', 'chances are off': 'Honesty', 'arrival times are off': 'Timing', 'model is old': 'Model age',
  'failing': 'API failing', 'slow': 'API slow', 'refusing': 'API refusing', 'strange latitudes': 'Asked latitude', 'strange longitudes': 'Asked longitude', 'strange widths': 'Asked width', 'strange speeds': 'Asked speed',
};
const over = g => g.value !== null && g.value > g.limit;
function readings() {
  const all = new Map();
  const put = (list, drill) => { for (const g of list) { const was = all.get(g.name); if (!was || (g.value ?? -1) / g.limit > (was.value ?? -1) / was.limit) all.set(g.name, {...g, drill}); } };
  put(room.gauges); for (const d of room.drills) if (drillsOn.has(d.id)) put(d.gauges, true);
  if (api) put(api.gauges, api.drill);
  const gap = Date.now() - new Date(room.runs[0].at);
  all.set('no news', {name: 'no news', label: 'Hours since the last run this page knows of', value: Math.round(gap / HOUR * 10) / 10, limit: LIMIT_LOST / HOUR, text: 'No run has been seen for a while. Either the pipeline has stopped, or this copy of the page is old.'});
  return all;
}
let ringing = new Map();
function lamps() {
  const now = readings(), before = ringing;
  ringing = new Map([...now].filter(([, g]) => over(g)));
  for (const name of acked) if (!ringing.has(name)) acked.delete(name);
  for (const [name, g] of now) {
    let b = document.querySelector(`.lamp[data-name="${name}"]`);
    if (!b) {
      b = el('button', SHORT[name] ?? (name === 'no news' ? 'Last run' : name), 'lamp'); b.type = 'button'; b.dataset.name = name; b.append(el('i'));
      b.addEventListener('click', () => { lampOpen = lampOpen === name ? null : name; lamps(); });
      $('lamps').append(b);
    }
    b.classList.toggle('on', g.value !== null); b.classList.toggle('ring', ringing.has(name)); b.classList.toggle('new', ringing.has(name) && !acked.has(name));
    b.setAttribute('aria-pressed', lampOpen === name);
    b.setAttribute('aria-label', `${b.firstChild.textContent}: ${g.value === null ? 'too early to tell' : ringing.has(name) ? 'alarm' : 'normal'}`);
    b.lastChild.style.width = (g.value === null ? 0 : Math.min(100, g.value / g.limit * 100)) + '%';
    if (ringing.has(name) && !before.has(name)) say(`Alarm: ${g.text}`, 'hot');
  }
  const fresh = [...ringing.keys()].filter(n => !acked.has(n)), g = lampOpen && now.get(lampOpen);
  $('detail').textContent = g ? `${g.label}: ${g.value === null ? 'too early to tell' : `${g.value}, limit ${g.limit}`}. ${over(g) || g.value === null ? g.text : 'Normal.'}` : ringing.size ? 'Tap a red lamp to see what is wrong.' : 'Tap a lamp to read it.';
  $('alarmnote').textContent = ringing.size ? `${ringing.size} ringing` : 'all quiet';
  $('ack').disabled = !fresh.length;
  const drill = drillsOn.size > 0, lost = ringing.has('no news');
  const m = $('master'), real = [...ringing.values()].filter(x => !x.drill).length;
  m.textContent = drill ? (ringing.size ? `Drill: ${plural(ringing.size, 'alarm', 'alarms')}` : 'Drill: no alarm') : lost && real === 1 ? 'No news' : ringing.size ? plural(ringing.size, 'alarm', 'alarms') : 'All quiet';
  m.className = 'master' + (ringing.size ? ' bad' : drill ? ' warn' : '') + (fresh.length ? ' new' : '');
  document.querySelector('#keys [data-to=alarms]').classList.toggle('ring', fresh.length > 0);
  $('drillled').className = 'led ' + (drill ? 'red' : 'off');
  horn(fresh.length > 0);
}
$('ack').addEventListener('click', () => { for (const n of ringing.keys()) acked.add(n); say('Alarms acknowledged'); lamps(); });
$('master').addEventListener('click', () => { channel('alarms'); if (ringing.size) { lampOpen = [...ringing.keys()].find(n => !acked.has(n)) ?? [...ringing.keys()][0]; lamps(); } });

/* Sound: two tones until someone acknowledges. Off unless asked for. */
let audio, beat = 0, sound = false;
function tone(f, at) {
  const o = audio.createOscillator(), g = audio.createGain();
  o.type = 'triangle'; o.frequency.value = f; g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(.11, at + .02); g.gain.setValueAtTime(.11, at + .22); g.gain.linearRampToValueAtTime(0, at + .28);
  o.connect(g).connect(audio.destination); o.start(at); o.stop(at + .3);
}
function horn(on) {
  if (!on || !sound) { clearInterval(beat); beat = 0; return; }
  if (beat) return;
  const play = () => { tone(740, audio.currentTime); tone(554, audio.currentTime + .32); };
  play(); beat = setInterval(play, 1300);
}
$('sound').addEventListener('click', () => {
  sound = !sound; audio ??= new (window.AudioContext || window.webkitAudioContext)(); audio.resume();
  $('sound').textContent = sound ? 'Sound on' : 'Sound off'; $('sound').setAttribute('aria-pressed', sound); lamps();
});

/* API */
const scope = $('scope'), sx = scope.getContext('2d');
const FAULTS = {
  askwide: {label: 'Send the API double widths', file: 'widths', twist: c => ({...c, half_width: Math.min(90, c.half_width * 2)})},
  askunits: {label: 'Send the API a wrong unit', file: 'units', twist: c => ({...c, speed: c.speed * 1000})},
};
function drawScope(now) {
  const [w, h] = fit(scope, sx); if (!w || !api) return;
  const top = 12, base = h - 6, most = 60, n = 90, step = (w - 26) / n;
  sx.clearRect(0, 0, w, h); sx.lineWidth = 1; sx.font = '13px Plex, sans-serif';
  for (const ms of [20, 40, 60]) { const y = base - (base - top) * ms / most; sx.strokeStyle = '#211f1a'; sx.beginPath(); sx.moveTo(13, y); sx.lineTo(w - 13, y); sx.stroke(); sx.fillStyle = '#6d685b'; sx.textAlign = 'right'; sx.fillText(`${ms} ms`, w - 13, y - 3); }
  const t = api.trace; if (!t.length) { sx.fillStyle = '#9A9588'; sx.textAlign = 'center'; sx.font = '15px Plex, sans-serif'; sx.fillText('No requests in the last hour', w / 2, h / 2); return; }
  // Live: the newest requests, still. Recorded: the same requests, played round and round.
  const shift = api.live || still ? 0 : now / 70, first = Math.floor(shift), part = shift - first;
  sx.beginPath(); let last;
  for (let i = 0; i <= n; i++) {
    const k = api.live || still ? t.length - 1 - n + i : (first + i) % t.length; if (k < 0) continue;
    const b = t[k], x = 13 + (i - part) * step, y = base - (base - top) * Math.min(1, b.ms / most);
    last ? sx.lineTo(x, y) : sx.moveTo(x, y); last = [x, y, b];
  }
  const bad = last[2].status >= 400; sx.lineJoin = 'round';
  sx.strokeStyle = bad ? 'rgba(255,59,43,.25)' : 'rgba(226,136,93,.25)'; sx.lineWidth = 6; sx.stroke();
  sx.strokeStyle = bad ? '#FF3B2B' : '#E2885D'; sx.lineWidth = 1.7; sx.stroke();
  sx.fillStyle = '#EFEBDF'; sx.beginPath(); sx.arc(last[0], last[1], 3, 0, 7); sx.fill();
}
function apiNumbers() {
  $('apinote').textContent = api.live ? 'live' : 'recording, not online yet';
  $('apiled').className = 'led' + (api.live ? '' : ' off');
  const cells = [['19 in 20 under', api.slow_ms === null ? 'none' : `${Math.round(api.slow_ms)} ms`], ['Requests', api.requests], ['Failed', api.failed], ['Refused', api.refused]];
  $('apinums').replaceChildren(...cells.map(([k, v], i) => { const d = el('div'); d.append(el('dt', k), el('dd', String(v), i > 1 && v ? 'bad' : '')); return d; }));
}
async function readApi() {
  const on = Object.keys(FAULTS).filter(k => drillsOn.has(k)), last = on.at(-1);
  if (live) api = {...await json('v1/watch' + (last ? `?test=${testRun}` : '')), live: true, drill: !!last};
  else { const f = last ? FAULTS[last].file : 'normal'; recorded[f] ??= await json(`recorded/${f}.json`); api = {...recorded[f], live: false, drill: !!last}; }
  apiNumbers();
}
async function sendBroken(twist) {
  const clouds = await json('data/sample.json'), queue = clouds.slice(0, 60).map(twist);
  testRun = 'c' + Math.random().toString(36).slice(2, 10);
  await Promise.all(Array.from({length: 6}, async () => { while (queue.length) await fetch('v1/what-if', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Test': testRun}, body: JSON.stringify(queue.pop())}); }));
}

/* Model */
const CHECKS = {'data is healthy': 'Data is healthy', 'beats the same chance for everyone': 'Beats guessing', 'chances are honest': 'Chances are honest', 'expects about the right number of arrivals': 'Expects the right number of hits', 'arrival times have not drifted': 'Arrival times have not drifted', 'forecasts do not jump': 'Forecasts do not jump'};
function model() {
  const v = room.versions.find(x => x.live);
  $('modelnote').textContent = `${v.version}, live`;
  $('checks').replaceChildren(...v.checks.map(c => { const li = el('li', '', c.passed ? '' : 'no'); const text = el('span', CHECKS[c.name] ?? c.name); text.append(el('small', c.detail)); li.append(el('i', '', 'led'), text); return li; }));
  $('duel').textContent = `Learned from ${v.cmes.toLocaleString('en-GB')} clouds.` + (duel ? ` Against NASA's model: ${duel.came} of ${duel.arrivals_needed} arrivals needed for a winner.` : '');
}

/* Drills */
function switches() {
  const list = [...room.drills.map(d => ({id: d.id, label: d.label, fault: d.fault})), ...Object.entries(FAULTS).map(([id, f]) => ({id, label: f.label, twist: f.twist}))];
  $('switches').replaceChildren(...list.map(d => {
    const b = el('button', '', 'sw'); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', 'false');
    b.append(el('span', d.label), el('i'));
    b.addEventListener('click', async () => {
      const on = !drillsOn.has(d.id); on ? drillsOn.add(d.id) : drillsOn.delete(d.id); b.setAttribute('aria-checked', on);
      const name = d.label[0].toLowerCase() + d.label.slice(1);
      say(on ? `Drill: ${name}. ${d.fault ?? ''}` : `Drill over: ${name}`);
      const had = new Set(ringing.keys());
      try { if (d.twist) { if (on && live) await sendBroken(d.twist); await readApi(); } } catch (error) { say('The API did not answer', 'hot'); console.error(error); }
      await new Promise(r => setTimeout(r, still ? 0 : 500));
      lamps();
      if (on && drillsOn.has(d.id) && ![...ringing.keys()].some(n => !had.has(n))) say('Nothing rang. No alarm catches this one, and we know it.');
    });
    return b;
  }));
}

/* Top bar */
const slotStart = t => { const every = room.every_hours * HOUR, shift = room.first_run_minute * 6e4; return Math.floor((t - shift) / every) * every + shift; };
function week(now) {
  const every = room.every_hours * HOUR, last = slotStart(now), born = Math.min(...room.runs.map(r => +new Date(r.at)));
  $('week').replaceChildren(...Array.from({length: SLOTS}, (_, i) => {
    const s = last - (SLOTS - 1 - i) * every, runs = room.runs.filter(r => { const t = +new Date(r.at); return t >= s && t < s + every; });
    const state = runs.length ? (runs.some(r => r.alarms.length || r.feed_ok === false) ? 'alarm' : 'ok') : s + every <= born ? '' : i === SLOTS - 1 ? 'due' : +new Date(room.as_of) < s ? '' : 'missed';
    const n = el('i', '', state); n.title = `${left(s)}: ${{ok: 'ran', alarm: 'ran with an alarm', missed: 'missed', due: 'due now', '': 'no record'}[state]}`; return n;
  }));
}
let second = 0;
function perSecond(now) {
  $('utc').textContent = new Date(now).toISOString().slice(11, 19); $('local').textContent = hms(now);
  $('next').textContent = span(slotStart(now) + room.every_hours * HOUR - now);
  clocks(now);
  if (++second % 30 === 0) { week(now); lamps(); }
}

/* Keys on a phone */
function channel(name) { $('wall').dataset.show = name; document.querySelectorAll('#keys button').forEach(b => b.setAttribute('aria-pressed', b.dataset.to === name)); if (name === 'log') $('log').scrollTop = $('log').scrollHeight; }
$('keys').addEventListener('click', e => { const b = e.target.closest('button'); if (b) channel(b.dataset.to); });

async function start() {
  [room, sky, duel] = await Promise.all([json('data/control.json'), json('data/now.json'), json('data/nasa.json').catch(() => null)]);
  try { await json('v1/watch'); live = true; } catch { live = false; }
  await readApi();
  wind = Array.from({length: still ? 0 : 170}, grain);
  board(); history(); model(); switches(); week(Date.now()); lamps(); perSecond(Date.now());
  const best = inFlight()[0] ?? sky.clouds[0]; if (best) pick(best, false);
  $('mapnote').textContent = `${plural(inFlight().length, 'cloud', 'clouds')} in flight, positions estimated`;
  setInterval(() => perSecond(Date.now()), 1000);
  if (live) setInterval(() => { if (!document.hidden) readApi().then(lamps).catch(() => say('The API did not answer', 'hot')); }, 5000);
  let then = performance.now();
  const frame = t => { if (t - then > 30) { const now = Date.now(); drawMap(now, Math.min(.1, (t - then) / 1000)); drawScope(now); then = t; } if (!still) requestAnimationFrame(frame); };
  if (still) { const all = () => { drawMap(Date.now(), 0); drawScope(Date.now()); }; all(); setInterval(all, 1000); } else requestAnimationFrame(frame);
}
start().catch(error => { $('master').textContent = 'No signal'; $('master').className = 'master bad'; $('log').append(el('li', 'The data could not be loaded. Check your connection, then reload.', 'hot')); console.error(error); });
}
