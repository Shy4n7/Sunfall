// The Sunfall control room. It reads the same files as the other page and, when the API is
// running, the API itself. Drills use readings made by the real alarm code on broken data.
{
const $ = id => document.getElementById(id);
const HOUR = 36e5, RAD = Math.PI / 180, AU = 149.6, SLOTS = 21, SLOT = 8 * HOUR, LOOK_AGAIN = 3 * 6e4;
const LIMIT_LOST = 13 * HOUR;
const still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
const two = n => String(n).padStart(2, '0');
const CHANCES = [[.05, 'Almost none'], [.25, 'Unlikely'], [.75, 'Maybe'], [2, 'Likely']];
const inWords = p => CHANCES.find(([top]) => p < top)[1];
const wait = ms => { const h = Math.round(ms / HOUR), d = Math.floor(h / 24); return h < 1 ? 'any minute' : d ? `in ${plural(d, 'day', 'days')}${h % 24 ? ` ${h % 24} h` : ''}` : `in ${plural(h, 'hour', 'hours')}`; };
const pct = p => p < .01 ? '<1%' : Math.round(p * 100) + '%';
const plural = (n, one, many) => n === 1 ? `${n} ${one}` : `${n.toLocaleString('en-GB')} ${many}`;
const fmt = options => { const f = new Intl.DateTimeFormat('en-GB', options); return t => f.format(new Date(t)); };
const clock12 = fmt({weekday: 'long', hour: 'numeric', hour12: true}), day12 = fmt({weekday: 'short', hour: 'numeric', hour12: true});
const hms = fmt({hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false});
const hm = fmt({hour: '2-digit', minute: '2-digit', hour12: false});
const dayName = fmt({weekday: 'long', day: 'numeric', month: 'long'});
const leftIn = fmt({day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false}), left = t => leftIn(t).replace(',', '');
const span = ms => { const s = Math.floor(Math.abs(ms) / 1000); return `${two(Math.floor(s / 3600))}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`; };
// The first read may use a copy that is a few minutes old, so the room opens at once. Newer numbers follow.
const json = async (path, cache = 'no-store') => {
  const r = await fetch(path, {cache});
  if (!r.ok || !(r.headers.get('content-type') ?? '').includes('json')) throw new Error(`${path}: ${r.status}`);
  return r.json();
};

let room, sky, scores, api, live = false, picked = null, lampOpen = null;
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

// Checks that found nothing new are told for the last day only, or they would bury the rest.
// What was told already is not told again when newer numbers come in.
const told = new Set();
function history() {
  const lines = [], day = Date.now() - 24 * HOUR;
  for (const c of sky.clouds) {
    lines.push([c.launch, `The Sun threw out a cloud, moving ${Math.round(c.speed)} km every second`]);
    if (c.nasa) lines.push([c.nasa.finished, `NASA's computer says the cloud from ${left(c.launch)} ${!c.nasa.arrival ? 'will miss us' : c.nasa.glancing ? 'might graze us' : 'will hit us'}`]);
  }
  for (const v of room.versions) lines.push([v.made_at, v.shipped ? 'It learned from the newest data and passed its exam' : 'It learned from the newest data but failed its exam, so the old version stays']);
  for (const r of room.runs) {
    if (new Date(r.at) > day || r.new_records || r.alarms.length) lines.push([r.at, `Checked NASA's records. ${plural(r.clouds, 'cloud', 'clouds')} from the past week, ${r.best >= .75 ? 'and at least one is likely to hit us' : r.best >= .25 ? 'and one might hit us' : 'none likely to hit us'}`]);
    if (r.alarms.length) lines.push([r.at, `Problem found: ${r.alarms.map(a => TROUBLE[a] ?? a).join(' ')}`, 'hot']);
  }
  lines.filter(l => !told.has(l[0] + l[1]) && told.add(l[0] + l[1])).sort((a, b) => new Date(a[0]) - new Date(b[0])).forEach(l => write(...l));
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

// Where it is heading, told the way a person would.
function heading(c) {
  const half = reach(c);
  if (half === null) return c.lat > 0 ? 'passing above Earth' : 'passing below Earth';
  if (Math.abs(c.lon) <= half) return 'coming our way';
  return Math.abs(c.lon) > 100 ? 'flying away from us' : 'passing beside Earth';
}
function board() {
  $('board').replaceChildren(...sky.clouds.map(c => {
    const li = el('li'), b = el('button'), first = el('span'), when = el('span');
    b.type = 'button'; c.when = el('small'); c.button = b;
    first.append(el('b', pct(c.chance_now)), el('small', inWords(c.chance_now).toLowerCase()));
    when.append(day12(c.expected), c.when);
    b.append(first, when, el('span', !c.nasa ? 'No word yet' : !c.nasa.arrival ? 'It misses' : c.nasa.glancing ? 'Might graze us' : 'It hits', !c.nasa?.arrival ? 'miss' : c.nasa.glancing ? 'edge' : 'hit'));
    b.addEventListener('click', () => pick(c, true)); li.append(b);
    return li;
  }));
}
function pick(c, byHand) {
  picked = c;
  for (const x of sky.clouds) x.button.setAttribute('aria-pressed', x === c);
  if (byHand) c.button.scrollIntoView({block: 'nearest'});
  const p = el('p'), far = el('p'); c.far = el('em');
  p.textContent = `This cloud is ${heading(c)}. We give it a ${pct(c.chance_now)} chance.`;
  far.append(c.far, ' from the Sun so far');
  $('target').replaceChildren(el('strong', inWords(c.chance_now) === 'Almost none' ? 'No worry' : inWords(c.chance_now)), p, far);
  if (byHand) say(`You picked the cloud from ${left(c.launch)}. It is ${heading(c)}`);
}
function clocks(now) {
  for (const c of sky.clouds) { const ms = new Date(c.expected) - now; c.when.textContent = ms >= 0 ? wait(ms) : 'should be here by now'; }
  if (picked?.far) picked.far.textContent = `${(AU * Math.min(9.99, flown(picked, now)) * 1000).toLocaleString('en-GB', {maximumFractionDigits: 0})},000 km`;
}
// One sentence that says it all.
function summary() {
  const now = Date.now(), flying = sky.clouds.filter(c => { const f = flown(c, now); return f < 1.2; });
  const likely = flying.filter(c => c.chance_now >= .75), maybe = flying.filter(c => c.chance_now >= .25 && c.chance_now < .75);
  const bad = [...ringing.values()].filter(g => !g.drill);
  let text;
  if (drillsOn.size) text = ringing.size ? `Practice: something was broken on purpose, and the room noticed. ${[...ringing.keys()].map(n => TROUBLE[n]).filter(Boolean)[0] ?? ''}` : 'Practice: something was broken on purpose, and nobody noticed. This is a gap we know about.';
  else if (bad.length) text = `Something needs a look. ${TROUBLE[bad[0].name] ?? bad[0].text}`;
  else if (likely.length) text = `${plural(likely.length, 'cloud is', 'clouds are')} likely to hit Earth, the first around ${clock12(likely.map(c => c.expected).sort()[0])}. Expect northern lights, and maybe trouble for satellites and GPS.`;
  else if (maybe.length) text = `${plural(maybe.length, 'cloud', 'clouds')} from the Sun might hit Earth. It could go either way.`;
  else text = `No solar storm is likely right now. The Sun threw out ${plural(flying.length, 'cloud that is', 'clouds that are')} still flying, and each one will probably miss us.`;
  $('sum').textContent = text; $('sum').classList.toggle('bad', ringing.size > 0);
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
    if (phone ? false : part === .5 || part === .75) { mx.fillStyle = '#6d685b'; mx.textAlign = 'left'; const [x, y] = at(R * part, 118); mx.fillText(`${Math.round(AU * part)} million km`, x + 3, y); }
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
  mx.font = '600 17px Plex, sans-serif'; mx.textAlign = 'left'; mx.fillText(phone ? 'You' : 'Earth, you are here', ex + 15, ey + 14);
  mx.fillStyle = '#F2A57E'; mx.textAlign = 'center'; mx.fillText('Sun', cx, cy - SUN - 13);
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
// The nine lamps. Each one stands for several checks.
const LAMPS = [
  ['Runs on time', ['no news'], 'It checks the Sun three times a day, by itself. The last check was recent.'],
  ['NASA is sending data', ['feed down', 'feed silent'], "Everything here starts with NASA's records of the Sun. They are arriving."],
  ['The data looks right', ['bad data', 'unusual distances from the Earth line', 'unusual longitudes', 'unusual widths', 'unusual speeds'], 'New clouds look like the ones seen before, so nothing seems broken on the way here.'],
  ['Its chances are honest', ['chances are off'], 'When it promised a number of hits, about that many came.'],
  ['Its timing is right', ['arrival times are off'], 'Clouds have been arriving close to the time it said.'],
  ['It keeps learning', ['model is old'], 'It studies the newest clouds once a week.'],
  ['It answers', ['failing', 'refusing'], 'Every question it was sent got an answer.'],
  ['It answers fast', ['slow'], 'Answers come back in a blink.'],
  ['It gets sane questions', ['strange latitudes', 'strange longitudes', 'strange widths', 'strange speeds'], 'It is asked about clouds like the ones it learned from. Otherwise its answers could not be trusted.'],
];
const TROUBLE = {
  'no news': 'It has not checked the Sun for a while. Either it stopped, or this copy of the page is old.',
  'feed down': 'Nothing has come from NASA for over a day, so new clouds could be missed.', 'feed silent': 'NASA answers, but has sent nothing new for a week.',
  'bad data': 'Too much of the data is broken.', 'unusual widths': 'The clouds suddenly look much wider or narrower than usual.', 'unusual speeds': 'The clouds suddenly look much faster or slower than usual.',
  'unusual longitudes': 'The clouds suddenly come from unusual directions.', 'unusual distances from the Earth line': 'The clouds suddenly all seem to aim at, or away from, Earth.',
  'chances are off': 'Far more or fewer clouds came than it promised.', 'arrival times are off': 'Clouds keep arriving much earlier or later than it says.', 'model is old': 'It has not passed an exam for four weeks, so it may be out of date.',
  'failing': 'Some questions get no answer.', 'refusing': 'Many questions make no sense, such as impossible speeds. Someone may be using the wrong unit.', 'slow': 'Answers are taking too long.',
  'strange widths': 'It is being asked about clouds of an unusual size.', 'strange speeds': 'It is being asked about clouds with unusual speeds.', 'strange latitudes': 'It is being asked about clouds in unusual places.', 'strange longitudes': 'It is being asked about clouds in unusual places.',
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
  for (const [name] of ringing) if (!before.has(name)) say(`Problem: ${TROUBLE[name] ?? ringing.get(name).text}`, 'hot');
  LAMPS.forEach(([label, names, fine], i) => {
    let b = $('lamps').children[i];
    if (!b) {
      b = el('button', label, 'lamp'); b.type = 'button'; b.append(el('span'));
      b.addEventListener('click', () => { lampOpen = lampOpen === i ? null : i; lamps(); });
      $('lamps').append(b);
    }
    const bad = names.filter(n => ringing.has(n)), known = names.some(n => now.get(n)?.value !== null && now.has(n));
    b.classList.toggle('ring', bad.length > 0); b.classList.toggle('new', bad.some(n => !acked.has(n))); b.classList.toggle('wait', !known);
    b.lastChild.textContent = bad.length ? 'Problem' : known ? 'OK' : 'Waiting';
    b.setAttribute('aria-pressed', lampOpen === i);
  });
  const fresh = [...ringing.keys()].filter(n => !acked.has(n));
  if (lampOpen === null) $('detail').textContent = ringing.size ? 'Tap a red lamp to see what is wrong.' : 'All green means the forecast can be trusted. Tap a lamp to see what it means.';
  else {
    const [, names, fine] = LAMPS[lampOpen], bad = names.filter(n => ringing.has(n)), g = bad.length && now.get(bad[0]);
    $('detail').textContent = g ? `${TROUBLE[bad[0]]} (It reads ${g.value}, and ${g.limit} is the limit.)` : names.some(n => now.has(n) && now.get(n).value !== null) ? fine : 'Nobody has asked it anything yet, so there is nothing to judge.';
  }
  $('ack').disabled = !fresh.length;
  const drill = drillsOn.size > 0, lost = ringing.has('no news');
  const m = $('master'), real = [...ringing.values()].filter(x => !x.drill).length;
  m.textContent = drill ? 'Practice' : lost && real === 1 ? 'No news' : ringing.size ? 'Problem' : 'All is well';
  m.className = 'master' + (ringing.size ? ' bad' : drill ? ' warn' : '') + (fresh.length ? ' new' : '');
  document.querySelector('#keys [data-to=alarms]').classList.toggle('ring', fresh.length > 0);
  $('drillled').className = 'led ' + (drill ? 'red' : 'off');
  horn(fresh.length > 0); summary();
}
$('ack').addEventListener('click', () => { for (const n of ringing.keys()) acked.add(n); say('You said: OK, I saw it'); lamps(); });
$('master').addEventListener('click', () => { channel('alarms'); if (ringing.size) { const n = [...ringing.keys()].find(k => !acked.has(k)) ?? [...ringing.keys()][0]; lampOpen = LAMPS.findIndex(l => l[1].includes(n)); lamps(); } });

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
  askwide: {label: 'Ask it about giant clouds', file: 'widths', twist: c => ({...c, half_width: Math.min(90, c.half_width * 2)})},
  askunits: {label: 'Ask it in the wrong unit', file: 'units', twist: c => ({...c, speed: c.speed * 1000})},
};
function drawScope(now) {
  const [w, h] = fit(scope, sx); if (!w || !api) return;
  const top = 22, base = h - 6, most = 60, n = 90, step = (w - 26) / n;
  sx.clearRect(0, 0, w, h); sx.lineWidth = 1; sx.font = '13px Plex, sans-serif';
  for (const ms of [20, 40, 60]) { const y = base - (base - top) * ms / most; sx.strokeStyle = '#211f1a'; sx.beginPath(); sx.moveTo(13, y); sx.lineTo(w - 13, y); sx.stroke(); sx.fillStyle = '#6d685b'; sx.textAlign = 'right'; sx.fillText(`${ms / 1000} s`, w - 13, y - 5); }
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
  $('apinote').textContent = api.live ? 'live' : 'a recording';
  $('apiled').className = 'led' + (api.live ? '' : ' off');
  const n = api.requests;
  $('apisay').textContent = !n ? 'Other programs can ask it about a cloud. Nobody has in the last hour.'
    : api.refused === n ? `It was asked ${n} questions and turned them all away, because the numbers were impossible.`
    : `Each peak is one answer. It got ${n} questions and took about ${(api.median_ms / 1000).toFixed(2)} seconds for each.${api.failed ? ` ${api.failed} got no answer.` : ' None went unanswered.'}`;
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
function model() {
  const s = scores.on_nasas_list ?? scores;
  const row = (label, low, high) => {
    const bins = s.said_and_came.filter(b => b.low >= low && b.high <= high), n = bins.reduce((t, b) => t + b.cmes, 0), share = bins.reduce((t, b) => t + b.cmes * b.came, 0) / n;
    const box = el('div', '', 'odds'), p = el('p'), dots = el('div'), came = share < .01 ? 'fewer than 1 in 100 came' : `${Math.round(share * 100)} in 100 came`;
    p.append(el('span', label), el('b', came)); dots.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < 20; i++) dots.append(el('i', '', i < Math.round(share * 20) ? 'y' : ''));
    box.append(p, dots); return box;
  };
  $('right').replaceChildren(row('When it says "likely"', .75, 1), row('When it says "maybe"', .25, .75), row('When it says "unlikely"', 0, .25));
  $('rightsay').textContent = `Tested on ${s.cmes.toLocaleString('en-GB')} past clouds. When one comes, it is off by about ${Math.round(s.hours_off)} hours.`;
}

/* Drills */
function switches() {
  const PLAIN = {feed: ["Cut off NASA's data", 'NASA goes silent for 30 hours.'], widths: ['Make every cloud look twice as wide', 'A month of wrong sizes comes in.'], aimed: ['Aim every cloud at Earth', 'A month of wrong directions comes in, all pointing at us.'], turned: ['Turn every cloud a little', 'A month of directions comes in, each a bit off.']};
  const list = [...room.drills.map(d => ({id: d.id, label: PLAIN[d.id]?.[0] ?? d.label, fault: PLAIN[d.id]?.[1] ?? d.fault})), ...Object.entries(FAULTS).map(([id, f]) => ({id, label: f.label, twist: f.twist}))];
  $('switches').replaceChildren(...list.map(d => {
    const b = el('button', '', 'sw'); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', 'false');
    b.append(el('span', d.label), el('i'));
    b.addEventListener('click', async () => {
      const on = !drillsOn.has(d.id); on ? drillsOn.add(d.id) : drillsOn.delete(d.id); b.setAttribute('aria-checked', on);
      const name = d.label[0].toLowerCase() + d.label.slice(1);
      say(on ? `Practice: ${name}. ${d.fault ?? ''}` : 'Practice over. Back to normal');
      const had = new Set(ringing.keys());
      try { if (d.twist) { if (on && live) await sendBroken(d.twist); await readApi(); } } catch (error) { say('It did not answer', 'hot'); console.error(error); }
      await new Promise(r => setTimeout(r, still ? 0 : 500));
      lamps();
      if (on && drillsOn.has(d.id) && ![...ringing.keys()].some(n => !had.has(n))) say('Nobody noticed. This one slips past every check, and we know it.');
    });
    return b;
  }));
}

/* Top bar */
const slotStart = (t, every = room.every_hours * HOUR) => { const shift = room.first_run_minute * 6e4; return Math.floor((t - shift) / every) * every + shift; };
// Each mark is a third of a day, one for every check. GitHub starts them late or skips one now and then.
function week(now) {
  const every = SLOT, last = slotStart(now, every), born = Math.min(...room.runs.map(r => +new Date(r.at)));
  $('week').replaceChildren(...Array.from({length: SLOTS}, (_, i) => {
    const s = last - (SLOTS - 1 - i) * every, runs = room.runs.filter(r => { const t = +new Date(r.at); return t >= s && t < s + every; });
    const state = runs.length ? (runs.some(r => r.alarms.length || r.feed_ok === false) ? 'alarm' : 'ok') : s + every <= born ? '' : i === SLOTS - 1 ? 'due' : +new Date(room.as_of) < s ? '' : 'missed';
    const n = el('i', '', state); n.title = `${left(s)}: ${{ok: 'checked', alarm: 'checked, with a problem', missed: 'missed', due: 'due now', '': 'not switched on yet'}[state]}`; return n;
  }));
}
let second = 0;
function perSecond(now) {
  $('local').textContent = hms(now);
  // Counts up from the last check. A countdown would be wrong: GitHub starts the next one hours late, and nobody can say how many.
  const last = +new Date(room.as_of), due = slotStart(last) + room.every_hours * HOUR;
  $('next').textContent = span(now - last);
  $('nextsay').textContent = now < due ? `since it last checked, next due ${hm(due)} or later` : 'since it last checked, next one is on its way';
  clocks(now);
  if (++second % 30 === 0) { week(now); lamps(); }
}

/* Keys on a phone */
function channel(name) { $('wall').dataset.show = name; document.querySelectorAll('#keys button').forEach(b => b.setAttribute('aria-pressed', b.dataset.to === name)); if (name === 'log') $('log').scrollTop = $('log').scrollHeight; }
$('keys').addEventListener('click', e => { const b = e.target.closest('button'); if (b) channel(b.dataset.to); });

/* Explanations. Every screen has a "?" and the tour strings the main ones together. */
const subject = () => picked ?? sky.clouds[0];
// A hundred clouds, some of them lit.
function hundred(lit) {
  const box = el('div', '', 'hundred');
  for (let i = 0; i < 100; i++) box.append(el('i', '', i < lit ? 'y' : ''));
  return box;
}
// The road from the Sun to Earth, with one cloud on it.
function road(c) {
  const part = Math.min(1, flown(c, Date.now())), box = el('div', '', 'road'), dot = el('b');
  dot.style.left = part * 100 + '%';
  const line = el('div'); line.append(dot); box.append(el('span', 'Sun'), line, el('span', 'Earth'));
  return box;
}
const HELP = {
  sum: [() => ({head: 'What is this place?', text: 'The Sun sometimes throws out huge clouds of hot gas. Most miss us. If one hits Earth, it can light up the night sky and disturb satellites, GPS and power lines. This room watches every cloud, and the big sentence at the top tells you how things stand.', pic: road(subject())})],
  map: [() => ({head: 'What are the curved lines?', text: 'Each one is a cloud, moving away from the Sun in the middle. You are at the bottom. The brighter the line, the likelier it is to hit us. A dotted line flies above or below Earth. Tap one to follow it.'})],
  board: [
    () => {
      const c = subject(), n = Math.round(c.chance_now * 100), s = scores.on_nasas_list ?? scores, bin = s.said_and_came.find(b => c.chance_now > b.low && c.chance_now <= b.high) ?? s.said_and_came[0];
      const real = bin.came < .01 ? 'fewer than 1' : `about ${Math.round(bin.came * 100)}`;
      return {head: `What does ${pct(c.chance_now)} mean?`, text: `Picture 100 clouds just like this one. ${n < 1 ? 'Fewer than 1' : `About ${n}`} would hit Earth and the rest would miss. It is like a chance of rain: nobody knows about this one cloud, only how often clouds like it hit.${bin.high <= .25 ? ` Small chances here are a bit too high. In our tests, ${real} in 100 like it came.` : ''}`, pic: hundred(n)};
    },
    () => {
      const c = subject(), s = scores.on_nasas_list ?? scores, days = (new Date(c.expected) - new Date(c.launch)) / 24 / HOUR;
      return {head: 'What is an arrival?', text: `It is the moment a cloud reaches Earth, if it is coming our way at all. Light makes the trip in 8 minutes. This cloud needs about ${days.toFixed(1)} days, so it would get here around ${clock12(c.expected)}. We are usually off by about ${Math.round(s.hours_off)} hours, early or late.`, pic: road(c)};
    },
    () => ({head: 'Why does NASA say something else?', text: 'NASA runs a big physics model. It answers "hits", "misses" or "might graze us", which means only the edge of the cloud could touch Earth. It never says how sure it is. Since 2010, about 70 in 100 of its hits came, but only 37 in 100 of its grazes. So a graze from NASA and a low chance from us can both be reasonable.', pic: hundred(37)}),
  ],
  alarms: [() => ({head: 'What are the green lamps?', text: 'They are like the lights in a car. Green means that part is fine. Red means something is wrong, so do not trust the forecast until it is fixed. Tap any lamp and it tells you what it watches.'})],
  log: [() => ({head: 'What is this list?', text: 'A diary that writes itself. Every cloud, every check of NASA\'s records and everything you press here is written down with its time. The newest is at the bottom.'})],
  api: [() => ({head: 'What is the wiggly line?', text: 'Other programs can ask this forecast a question. Each peak is one answer, and a taller peak took longer. For scale, a blink takes about 0.1 to 0.4 seconds, and most answers here take less than a tenth of one.'})],
  model: [() => ({head: 'How do we know it is right?', text: 'We made it forecast thousands of old clouds without telling it what happened, then checked. When it said "likely", most came. When it said "unlikely", almost none did. When it said "maybe", it was close to a coin toss, and that is honest: those are the hard ones.'})],
  drills: [() => ({head: 'Why break it?', text: 'Like a fire drill. Flip a switch to plant a fault, and see if a lamp turns red. Nothing real is harmed. One of the switches fools every lamp, and we left it in so you can see the gap.'})],
};
const TOUR = ['sum', 'map', 'board', 'alarms', 'model', 'drills'].flatMap(k => HELP[k].map(card => [k, card]));
let deck = null, step = 0, opener = null;
function card() {
  document.querySelectorAll('.lit').forEach(n => n.classList.remove('lit'));
  document.body.classList.toggle('touring', !!deck); $('tour').hidden = !deck;
  if (!deck) { opener?.focus(); return; }
  const [where, make] = deck[step], {head, text, pic} = make();
  if (where !== 'sum' && where !== 'map') channel(where);
  const lit = where === 'sum' ? $('sum') : document.querySelector(`[data-tour=${where}]`), last = step === deck.length - 1;
  lit.classList.add('lit');
  const box = lit.getBoundingClientRect();
  document.body.classList.toggle('up', box.top + box.height / 2 > innerHeight * .52);
  $('tourcount').textContent = deck.length > 1 ? `${step + 1} of ${deck.length}` : '';
  $('tourhead').textContent = head; $('toursay').textContent = text; $('tourpic').replaceChildren(...(pic ? [pic] : []));
  $('tournext').textContent = last ? (deck === TOUR ? 'Try it' : 'Got it') : 'Next'; $('tourend').hidden = last; $('tourback').hidden = step === 0; $('tournext').focus();
}
function open_(cards, from) { deck = cards; step = 0; opener = from; card(); }
const shut = () => { deck = null; card(); };
$('explain').addEventListener('click', e => { if (sky) open_(TOUR, e.currentTarget); });
$('tournext').addEventListener('click', () => { if (step === deck.length - 1) shut(); else { step++; card(); } });
$('tourback').addEventListener('click', () => { step--; card(); });
$('tourend').addEventListener('click', shut);
addEventListener('keydown', e => { if (e.key === 'Escape' && deck) shut(); });
document.querySelectorAll('[data-tour]').forEach(screen => {
  const b = el('button', '?', 'why'), k = screen.dataset.tour; b.type = 'button'; b.setAttribute('aria-label', `Explain: ${screen.getAttribute('aria-label')}`);
  b.addEventListener('click', () => { if (sky) open_(HELP[k].map(c => [k, c]), b); }); screen.querySelector('h2').append(b);
});

// The page asks for newer numbers while it is open, so it can be left running on a screen.
async function lookAgain() {
  if (document.hidden) return;
  const fresh = await json('data/control.json');
  if (new Date(fresh.as_of) <= new Date(room.as_of)) return;
  const [clouds, tested] = await Promise.all([json('data/now.json'), json('data/scores.json')]), was = picked?.id;
  room = fresh; sky = clouds; scores = tested;
  board(); model(); history(); week(Date.now()); lamps(); clocks(Date.now());
  const best = sky.clouds.find(c => c.id === was) ?? inFlight()[0] ?? sky.clouds[0]; picked = null; if (best) pick(best, false);
}
async function start() {
  const asked = location.hostname.endsWith('.github.io') ? false : json('v1/watch').then(() => true, () => false); // the public copy has no API to ask
  [room, sky, scores] = await Promise.all(['control', 'now', 'scores'].map(name => json(`data/${name}.json`, 'default')));
  live = await asked;
  await readApi();
  wind = Array.from({length: still ? 0 : 170}, grain);
  board(); history(); model(); switches(); week(Date.now()); lamps(); perSecond(Date.now());
  const best = inFlight()[0] ?? sky.clouds[0]; if (best) pick(best, false);
  $('mapnote').textContent = 'Places are estimates';
  if (matchMedia('(min-width:680px) and (max-width:999px)').matches) channel('alarms');
  setInterval(() => perSecond(Date.now()), 1000);
  const again = () => lookAgain().catch(error => console.warn('No newer numbers yet', error));
  setTimeout(again, 1500); setInterval(again, LOOK_AGAIN); document.addEventListener('visibilitychange', again); document.addEventListener('prerenderingchange', again);
  if (live) setInterval(() => { if (!document.hidden) readApi().then(lamps).catch(() => say('It did not answer', 'hot')); }, 5000);
  let then = performance.now();
  const frame = t => { if (t - then > 30) { const now = Date.now(); drawMap(now, Math.min(.1, (t - then) / 1000)); drawScope(now); then = t; } if (!still) requestAnimationFrame(frame); };
  if (still) { const all = () => { drawMap(Date.now(), 0); drawScope(Date.now()); }; all(); setInterval(all, 1000); } else requestAnimationFrame(frame);
}
start().catch(error => { $('master').textContent = 'No signal'; $('master').className = 'master bad'; $('log').append(el('li', 'The data could not be loaded. Check your connection, then reload.', 'hot')); console.error(error); });
}
