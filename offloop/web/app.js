"use strict";
// Интерфейс Offloop. Песни и правила подбора живут на сервере (offloop/app.py), здесь экран и звук.

const $ = (s, e = document) => e.querySelector(s), $$ = (s, e = document) => [...e.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = s => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");

const KOFI = "https://ko-fi.com/dezfix";

// ---------- связь с сервером
class ApiError extends Error { constructor(name, text) { super(text); this.name = name; } }
async function api(method, path, body, opt = {}) {
  let r;
  try {
    r = await fetch("/api/" + path, {method, headers: {"X-Offloop": "1", "Content-Type": "application/json"}, body: method === "GET" ? undefined : JSON.stringify(body || {}), ...opt});
  } catch { throw new ApiError("server", L("Offloop закрыт. Запусти его снова")); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(j.error || "server", L(j.text) || L("Что-то пошло не так"));
  return j;
}
const sayError = e => { if (!(e instanceof ApiError)) console.error(e); toast(e instanceof ApiError ? e.message : L("Что-то пошло не так")); };

// ---------- приложение Android: шторка, экран блокировки, файлы (android/app/src/main/java)
const phone = window.OffloopPhone;
let told = "", toldLook = "";
function tellPhone(now) {
  if (!phone) return;
  const css = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim(), look = view.full ? "#0d101a" : css;
  if (look !== toldLook) phone.look(toldLook = look);
  tellMenu();
  if (!cur || (!playing && !told)) return; // пока ничего не играло, шторка не нужна
  const t = cur.track, key = t.id + playing;
  if (now || key !== told) { told = key; phone.state(JSON.stringify({title: t.title, artist: t.artist, art: t.art, mirrors: t.mirrors || "", playing, pos: Math.round((el().currentTime || 0) * 1000), len: t.duration * 1000})); }
}
// Что можно включить из машины (Android Auto). Телефон помнит список, даже когда Offloop закрыт. Номер пункта: действие и его значение
let toldMenu = "";
function tellMenu() {
  const lists = S.playlists.filter(p => p.tracks.length).map(p => ["plplay:" + p.id + ":0", p.name, `${L("Песен:")} ${p.tracks.length}`, L("Плейлисты")]);
  const start = L("Сюрпризы"), say = JSON.stringify([["wow:", L("Удиви меня"), L("Музыка, которой ты ещё не слышал"), start], ["fest:any", L("Открытия"), L("Малоизвестные артисты и новинки, которых ты ещё не слышал"), start],
    ...(S.liked.length ? [["all:like", L("Любимое"), `${L("Песен:")} ${S.liked.length}`, start]] : []), ...lists.slice(0, 50), ...Object.keys(TOPIC).map(k => ["playmix:" + k, TOPIC[k][0], TOPIC[k][1], L("Миксы")])]);
  if (say !== toldMenu) phone.menu?.(toldMenu = say);
}
function phoneDo(id) { // плейлист могли удалить, а машина ещё помнит
  const [what, v] = [id.slice(0, id.indexOf(":")), id.slice(id.indexOf(":") + 1)];
  return what === "plplay" && !list(+v.split(":")[0])?.tracks.length || what === "all" && !S.liked.length ? act("wow", "") : act(what, v);
}
async function phoneFind(text) { // «Окей, включи … в Offloop»
  if (!text.trim()) return playing || act("wow", "");
  try {
    const r = await api("GET", "search?" + new URLSearchParams({q: text}));
    if (r.tracks.length) await start(know(r.tracks)[0]); else toast(L("Ничего не нашлось. Попробуй другое название."));
  } catch (e) { sayError(e); }
}
// Кнопка «Назад» на телефоне. false: возвращаться некуда, приложение сворачивается
function goBack() {
  if ($("#scan").open) scanOff(); else if (dlg().open) dlg().close(); else if (view.step >= 0) ACT.hi(view.step - 1); else if (view.eq) view.eq = false; else if (view.full) view.full = false; else if (view.sec) view.sec = ""; else if (view.v === "artist") ACT.back(); else if (view.v === "mix") view.v = view.mixFrom; else if (view.v === "find" && view.list) { ACT.genre(view.genre); return render(), true; } else if (view.genre) view.genre = "";
  else if (view.v === "pl") view.v = "lib"; else if (view.v !== "home") view.v = "home"; else return false;
  render(); return true;
}

// ---------- своя шапка окна Windows (offloop/window.py)
const desk = new URLSearchParams(location.search).has("window");
let win = {own: false, max: false}, winTimer;
async function askWindow() { win = await api("GET", "window").catch(() => win); headView(); }
function headView() {
  const e = $("#bar"); if (!desk || !S) return;
  e.hidden = !win.own; document.documentElement.classList.toggle("desk", win.own);
  tellTray();
  if (win.own) fill(e, `<i class="edge"></i>${LOGO}<span class="el">${esc(document.title)}</span>${b("win", "min", "", ic("wmin"), L("Свернуть"))}${b("win", "max", "", ic(win.max ? "wback" : "wmax"), win.max ? L("Вернуть размер") : L("Развернуть"))}${b("win", "close", "x", ic("wclose"), L("Закрыть"))}`);
}
let trayTold = "";
function tellTray() {
  if (!win.own) return;
  const t = cur?.track, say = JSON.stringify({song: t ? `${t.title} · ${t.artist}` : "", hint: L("Offloop остался в трее, возле часов. Закрыть совсем: правая кнопка, «Выйти»."), menu: [
    ["toggle", playing ? L("Пауза") : L("Играть")], ["next", L("Следующая")], ["prev", L("Предыдущая")], ["like", t && has(S.liked, t.id) ? L("Убрать из любимого") : L("В любимое")], ["wow", L("Удиви меня")],
    ["-", ""], ["show", L("Открыть Offloop")], ["quit", L("Выйти")]]});
  if (say !== trayTold) { trayTold = say; api("PUT", "tray", JSON.parse(say)).catch(() => { trayTold = ""; }); }
}
if (desk) {
  addEventListener("resize", () => { clearTimeout(winTimer); winTimer = setTimeout(askWindow, 120); });
  $("#bar").addEventListener("pointerdown", e => { if (e.target.matches(".edge") && !win.max) api("POST", "window/top").catch(() => {}); });
}

// ---------- обновление приложения (offloop/update.py)
let U = {}, upTimer, upNow = false, upLater = "", upSeen = 0;
async function askUpdate(what) {
  U = await api(what ? "POST" : "GET", "update" + (what ? "/" + what : ""));
  clearTimeout(upTimer);
  if (U.on) upTimer = setTimeout(() => askUpdate().catch(() => {}), U.stage === "loading" ? 700 : U.asked ? 600000 : 1500); // GitHub ещё не ответил: ждём
  if (upNow && U.stage === "ready") { upNow = false; installUpdate(); }
  if (U.error) upNow = false;
  render(); upOffer();
}
function opened() { upSeen = Date.now(); return askUpdate("open").catch(() => {}); } // приложение открыли или вернулись в него
// Окно по центру. Только сразу после входа: посреди работы хватает полоски на главной
function upOffer() {
  const d = dlg(), shown = d.open && d.className === "upd";
  if (!U.version) { if (shown) d.close(); return; }
  if (!shown) {
    if (upLater === U.version || Date.now() - upSeen > 60000 || d.open || $("#scan").open || view.step >= 0 || document.activeElement?.matches("input:not([type=range])")) return;
    song = null; d.className = "upd"; d.html = "";
    d.innerHTML = `${LOGO}<h2>${L("Вышла новая версия:")} ${esc(U.version)}</h2><p class="m s">${L("Сейчас стоит:")} ${esc(S.version)}. ${out(`https://github.com/DezFix/Offloop/releases/tag/v${esc(U.version)}`, L("Что нового"))}</p><p class="m upt" role="status"></p><div class="ft"></div>`;
    d.showModal();
  }
  fill($(".upt", d), U.error ? esc(L(U.error)) : upText()); fill($(".ft", d), upB() + b("close", "", "chip tall", L("Позже")));
}
async function installUpdate() {
  const r = await api("POST", "update/install").catch(sayError);
  if (phone && r) { toast(r.path ? L("Обновляю. Offloop закроется, потом открой его снова") : L("Обновление не поставилось")); if (r.path) phone.install(r.path); }
}
const upText = () => U.stage === "loading" ? `${L("Скачиваю…")} ${U.progress} %` : U.stage === "ready" && !phone ? L("Установится само, когда выйдешь из Offloop.") : `${L("Размер:")} ${Math.round(U.size / 1048576)} ${L("МБ")}`;
const upB = () => b("upgo", "", "btn", L("Обновить"), "", U.stage === "loading" && upNow);
const upCard = () => !U.version ? "" : `<div class="ask"><div><b>${L("Вышла новая версия:")} ${esc(U.version)}</b><p class="m s">${upText()}</p></div><div class="chips">${upB()}</div></div>`;

// ---------- состояние
let S = null, cfg = {}, cur = null, nxt = null, picking = null, pickError = null, peek = false, ctx = null;
let fest = null; // что играет подряд: праздник, открытия (any), музыка из игр (game) или кино (screen)
let playing = false, left = 0, sleep = "0", rec = null, fresh = [], past = [], fails = 0;
const view = {v: "home", tab: "all", p: null, mixFrom: "find", plq: "", sort: "own", to: null, sec: "", q: "", genre: "", list: null, full: false, card: "", artist: null, from: "home", more: false, eq: false, step: -1};
const found = {tracks: null, heard: [], lists: [], error: "", busy: false};
const T = new Map(); // все песни, которые показаны на экране
const know = l => { l.forEach(t => T.set(t.id, t)); return l; };
const has = (l, id) => l.some(t => t.id === id);

async function load() {
  S = await api("GET", "state"); cfg = S.settings;
  [S.liked, S.banned, S.history, ...S.playlists.map(p => p.tracks), ...S.resume.map(r => r.tracks)].forEach(know);
}
function change(values) {
  Object.assign(cfg, values);
  return api("PATCH", "settings", values).catch(sayError);
}

// ---------- звук: два плеера, чтобы одна песня плавно переходила в другую
const els = [new Audio(), new Audio()];
let a = 0, graph = null, ramps = new Map(), lastPos = 0;
els.forEach(e => { e.crossOrigin = "anonymous"; e.preload = "auto"; e.gain = 1; });
const el = () => els[a];
// ---------- одинаковая громкость песен: каждую подгоняем к одному уровню, дальше решает регулятор
const LEVEL = -14, USUAL = -9, BOOST = 9; // LUFS; громкость песни, о которой ничего не известно; предел усиления, дБ
function loudness(t) { // узнаём заранее, чтобы песня сразу началась как надо
  t.loud ||= api("GET", `tracks/${encodeURIComponent(t.id)}/loudness`).then(r => { t.lufs = r.lufs; fit(); }).catch(() => { t.loud = null; });
}
function fit() {
  if (!graph) return;
  els.forEach((e, i) => {
    const g = graph.song[i].gain, value = cfg.same && e.song ? 10 ** (Math.min(BOOST, LEVEL - (e.song.lufs ?? USUAL)) / 20) : 1;
    if (e.fit === value) return;
    e.fit = value; g.cancelScheduledValues(0);
    if (e.paused || e.currentTime < 0.3) g.value = value; else g.setTargetAtTime(value, graph.c.currentTime, 0.4); // посреди песни меняем плавно
  });
}
// ---------- эквалайзер: 10 полос, срезы, ширина стерео
const FREQ = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
const EQ = {flat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0], bass: [6, 6, 4, 2, 0, 0, 0, 0, 0, 0], voice: [-4, -3, -1, 1, 3, 4, 4, 2, 0, -1], soft: [1, 2, 2, 1, 0, -1, -2, -4, -5, -6], rock: [4, 3, 2, 0, -2, -1, 1, 3, 4, 4], pop: [-1, 0, 1, 3, 4, 4, 2, 0, -1, -1], dance: [5, 6, 4, 0, -1, 0, 1, 3, 3, 2], classic: [3, 2, 1, 0, 0, 0, -1, 1, 2, 3]};
const bandsNow = () => cfg.eq === "own" ? cfg.bands : EQ[cfg.eq];
function filters(c) { // срез низких, 10 полос, срез высоких
  return [0, ...FREQ, 0].map(f => { const x = c.createBiquadFilter(); x.type = "peaking"; if (f) { x.frequency.value = f; x.Q.value = 1.1; } return x; });
}
function tune(line) {
  const on = cfg.eqon, bands = bandsNow(), cut = (x, type, f) => { x.type = on && f ? type : "peaking"; x.gain.value = 0; x.Q.value = on && f ? 0.707 : 1; x.frequency.value = f || 1000; };
  cut(line[0], "highpass", cfg.lowcut); cut(line[11], "lowpass", cfg.highcut);
  bands.forEach((v, i) => line[i + 1].gain.value = on ? v : 0);
}
let probe = null;
function response(points) { // громкость каждой частоты в децибелах: для графика и запаса от перегрузки
  probe ||= filters(new OfflineAudioContext(1, 1, 48000)); tune(probe);
  const f = Float32Array.from({length: points}, (_, i) => 20 * 1000 ** (i / (points - 1))), all = new Float32Array(points), m = new Float32Array(points), p = new Float32Array(points);
  for (const x of probe) { x.getFrequencyResponse(f, m, p); m.forEach((v, i) => all[i] += 20 * Math.log10(Math.max(v, 1e-4))); }
  return [...all];
}
function wire() {
  if (!graph && window.AudioContext) {
    const c = new AudioContext(), pre = c.createGain(), line = filters(c), comp = c.createDynamicsCompressor();
    const wide = c.createGain(), split = c.createChannelSplitter(2), merge = c.createChannelMerger(2), same = [c.createGain(), c.createGain()], other = [c.createGain(), c.createGain()];
    wide.channelCount = 2; wide.channelCountMode = "explicit"; // одноканальная запись должна звучать в обоих ушах
    const song = els.map(e => { const g = c.createGain(); c.createMediaElementSource(e).connect(g).connect(pre); return g; });
    const limit = c.createDynamicsCompressor(); limit.threshold.value = -2; limit.knee.value = 0; limit.ratio.value = 20; limit.attack.value = 0.002; limit.release.value = 0.1; // усиленная тихая песня не должна хрипеть
    [pre, ...line, wide, split].reduce((x, y) => x.connect(y));
    for (const i of [0, 1]) { split.connect(same[i], i); same[i].connect(merge, 0, i); split.connect(other[i], i); other[i].connect(merge, 0, 1 - i); }
    const ear = c.createAnalyser(); ear.fftSize = 4096; ear.smoothingTimeConstant = 0.78;
    merge.connect(comp).connect(limit).connect(c.destination); limit.connect(ear);
    graph = {c, song, pre, line, same, other, comp, ear};
  }
  if (graph) {
    tune(graph.line); fit();
    graph.pre.gain.value = 10 ** (-Math.max(0, ...response(60)) / 20); // поднятые полосы не должны хрипеть
    const w = cfg.eqon ? cfg.width / 100 : 1;
    graph.same.forEach(x => x.gain.value = (1 + w) / 2); graph.other.forEach(x => x.gain.value = (1 - w) / 2);
    graph.comp.threshold.value = cfg.level ? -26 : 0; graph.comp.ratio.value = cfg.level ? 4 : 1;
    if (playing) graph.c.resume();
  }
}
const soundChanged = () => { if (graph) wire(); };
function drawCurve() {
  const e = $("[data-t=curve]"); if (!e) return;
  const key = JSON.stringify([cfg.eqon, bandsNow(), cfg.lowcut, cfg.highcut]); if (e.key === key) return;
  e.key = key; e.setAttribute("d", "M" + response(90).map((v, i) => `${(i / 89 * 300).toFixed(1)} ${Math.min(80, Math.max(0, 40 - v * 2.6)).toFixed(1)}`).join("L"));
}
// Живые столбики в быстром эквалайзере: что слышно в каждой из 10 полос прямо сейчас
let dancing = false, heights = FREQ.map(() => 0);
function dance() {
  const c = $(".eqp canvas");
  if (!view.eq || !c || calm()) return dancing = false;
  requestAnimationFrame(dance);
  const w = c.width = c.clientWidth * devicePixelRatio, h = c.height = c.clientHeight * devicePixelRatio, g = c.getContext("2d");
  if (!w) return;
  const data = graph && playing ? new Float32Array(graph.ear.frequencyBinCount) : null, hz = graph ? graph.c.sampleRate / graph.ear.fftSize : 1;
  if (data) graph.ear.getFloatFrequencyData(data);
  const quiet = 20 * Math.log10(Math.max(el().volume, 0.01)); // столбики не должны зависеть от громкости
  g.fillStyle = getComputedStyle(c).color;
  if (cfg.hot === "logo") { const r = g.createLinearGradient(0, 0, w, 0); [[0, "#1ee6d8"], [0.45, "#a13bd6"], [0.72, "#f2557e"], [1, "#ffa04a"]].forEach(x => r.addColorStop(...x)); g.fillStyle = r; }
  const cell = w / FREQ.length, wide = cell * 0.5, dot = 3 * devicePixelRatio;
  FREQ.forEach((f, i) => {
    let top = -200; if (data) for (let n = Math.max(1, Math.floor(f / 1.41 / hz)); n <= f * 1.41 / hz && n < data.length; n++) top = Math.max(top, data[n]);
    const want = Math.min(1, Math.max(0, (top - quiet + i * 2.5 + 80) / 65)); // верхние частоты в музыке всегда тише, приподнимаем их
    heights[i] += (want - heights[i]) * 0.35;
    const y = Math.max(dot, heights[i] * h); g.beginPath(); g.roundRect(cell * i + (cell - wide) / 2, h - y, wide, y, dot); g.fill();
  });
}
const loud = e => e.volume = Math.max(0, Math.min(1, (phone ? 1 : (cfg.vol / 100) ** 1.6) * e.gain));
function ramp(e, to, sec, then) {
  clearInterval(ramps.get(e));
  const from = e.gain, t0 = performance.now();
  const step = () => {
    const k = sec ? Math.min(1, (performance.now() - t0) / 1000 / sec) : 1;
    e.gain = from + (to - from) * k; loud(e);
    if (k === 1) { clearInterval(ramps.get(e)); ramps.delete(e); then?.(); }
  };
  ramps.set(e, setInterval(step, 50)); step();
}
function source(t) { return "/api/stream/" + encodeURIComponent(t.id); }
function put(e, t) { e.song = t; loudness(t); fit(); if (e.track !== t.id) { e.track = t.id; e.src = source(t); } }
const drop = e => { e.pause(); e.track = null; e.removeAttribute("src"); e.load(); };

function sound(t, fadeIn, at = 0) {
  const old = el(); a ^= 1; const e = el();
  clearInterval(ramps.get(e)); ramps.delete(e);
  put(e, t); if (e.currentTime || at) e.currentTime = at;
  lastPos = at;
  if (!old.paused && !old.ended) ramp(old, 0, fadeIn || 0.25, () => drop(old)); else drop(old);
  e.gain = fadeIn ? 0 : 1; loud(e); if (fadeIn) ramp(e, 1, fadeIn);
  resume();
}
function reopen(e, pos) { e.src = source(cur.track) + "?again"; e.currentTime = pos; }
function resume() {
  if (el().error) reopen(el(), lastPos); // пока стояла пауза, телефон усыпил приложение и поток песни оборвался
  playing = true; wire();
  el().play().catch(e => { if (e.name === "NotAllowedError") { playing = false; render(); toast(L("Нажми «Играть», чтобы включить звук")); } });
}
function pause() { playing = false; els.forEach(e => e.pause()); saveSpot(); }
// Место в песне: если телефон выгрузит приложение, песня продолжится отсюда
let spotAt = 0;
function saveSpot() {
  if (!cur || !el().track) return;
  spotAt = Date.now();
  api("PUT", "spot", {id: cur.track.id, at: lastPos}, {keepalive: true}).catch(() => {});
}

els.forEach(e => {
  e.addEventListener("timeupdate", () => {
    if (e !== el() || !cur || !e.readyState) return;
    const d = e.currentTime - lastPos; if (d > 0 && d < 2) cur.heard += d;
    lastPos = e.currentTime; tick();
    if (playing && Date.now() - spotAt > 15000) saveSpot();
    const rest = e.duration - e.currentTime;
    if (!playing || !(e.duration > 0)) return;
    const q = queued()?.t || (cfg.after === "stop" && ctx ? null : nxt?.track);
    if (rest < 25 && q) put(els[a ^ 1], q); // следующая песня загружается заранее
    if (cfg.fade && rest <= cfg.fade && e.duration > cfg.fade * 3 && !cur.leaving) { cur.leaving = true; forward(true); }
  });
  // звонок или другое приложение останавливают и включают звук сами, кнопка должна это показать
  e.addEventListener("pause", () => { if (e === el() && playing && e.track && e.paused && !e.ended && !e.error) { playing = false; saveSpot(); render(); } });
  e.addEventListener("play", () => { if (e === el() && !playing && cur && !e.paused) { playing = true; wire(); render(); } });
  e.addEventListener("ended", () => { if (e === el() && !cur?.leaving) forward(true); });
  e.addEventListener("playing", () => { if (e === el()) { fails = 0; tellPhone(true); } });
  e.addEventListener("error", () => { if (e === el() && e.track && playing) broken(e.error?.message || `${L("код")} ` + e.error?.code); else if (e !== el()) e.track = null; });
});
let stuckAt = -1, stuckFor = 0, stuckMax = 20, retryIn = 0, retryStep = 5;
async function broken(why) {
  const t = cur.track, e = el(), pos = lastPos;
  console.info(`Offloop: сбой звука (${why}) на ${Math.round(pos)} с, ${t.id}`);
  stuckFor = 0; stuckMax = 20;
  if (!cur.retried) { // связь могла моргнуть: продолжаем ту же песню с того же места
    cur.retried = true;
    reopen(e, pos);
    e.play().catch(() => {});
    return;
  }
  try {
    await api("POST", `tracks/${encodeURIComponent(t.id)}/check`);
    if (cur.track !== t) return;
    if (++fails >= 4) { pause(); render(); return toast(L("Песни не открываются. Попробуй немного позже")); }
    toast(`${L("«")}${t.title}${L("» сейчас недоступна, включаю другую")}`);
    if (nxt?.track.id === t.id) await pick();
    if (cur.heard < 30) cur.play = null; // песню не пропустили, она не заиграла: на вкус это не влияет
    forward();
  } catch (e) { pause(); el().track = null; render(); sayError(e); }
}

// ---------- очередь
// списки, которых нет среди плейлистов: миксы, а также любимое и история, когда их включают целиком
const made = {};
const list = id => made[id] || S.playlists.find(p => p.id === +id);
let soon = []; // песни, которые попросили включить следующими
function queued() {
  if (soon.length) return {t: soon[0], soon: true};
  const p = ctx && list(ctx.p); if (!p) return null;
  const all = p.tracks.map((t, n) => ({t, n})).filter(x => !has(S.banned, x.t.id));
  return all.find(x => x.n > ctx.n) || (cfg.after === "loop" ? all[0] : null) || null;
}
function pick(skip = [], surprise) {
  nxt = null; pickError = null; peek = cfg.open;
  const mine = picking = api("POST", "next", {now: cur?.by?.includes("holiday") ? null : cur?.track.id ?? null, skip, surprise, holiday: fest, find: fest, last: found2(cur?.by), lang: document.documentElement.lang}).then(r => {
    if (picking !== mine) return;
    know([r.track, ...(r.alt ? [r.alt.track] : [])]).forEach(loudness); nxt = r; if (!r.by.some(k => FIND[k] || k === "holiday")) fest = null; // праздник или открытия закончились
  }).catch(e => { if (picking === mine) pickError = e; }).finally(() => { if (picking === mine) { picking = null; render(); } });
  render();
  return mine;
}
function finish() {
  if (!cur?.play) return;
  return api("POST", `plays/${cur.play}/end`, {heard: cur.heard}, {keepalive: true}).catch(() => {});
}
// Место в плейлисте, альбоме или миксе: на главной его можно продолжить даже после перезапуска
const bare = id => String(id ?? "").replace(/^go-/, "");
function remember(c, t) {
  const p = c && list(c.p); if (p?.tracks[c.n]?.id !== t.id) return;
  const id = bare(p.id), own = /^\d+$/.test(id), done = c.n >= p.tracks.length - 1; // началась последняя песня: продолжать нечего
  const entry = {id, name: p.name, kind: p.kind || (id.startsWith("mix-") ? "mix" : ""), at: done ? null : t.id, tracks: own ? [] : p.tracks.slice(0, 1000)};
  S.resume = (S.resume || []).filter(r => r.id !== id); if (!done) S.resume = [entry, ...S.resume].slice(0, 6);
  api("PUT", "resume", {...entry, tracks: entry.tracks.map(x => x.id)}).catch(() => {});
}
function unfinished() {
  return (S.resume || []).filter(r => r.id !== bare(ctx?.p) && r.id !== week?.id).map(r => {
    const own = /^\d+$/.test(r.id) && list(r.id), tracks = own ? own.tracks : r.tracks;
    return {...r, own: !!own, name: own ? own.name : r.name, tracks, n: Math.max(0, tracks.findIndex(t => t.id === r.at))};
  }).filter(r => r.tracks.length > 1).slice(0, 2);
}
async function start(t, {by = [], fans = 0, jump = false, c = null, fadeIn = 0, back = false, at = 0} = {}) {
  const done = finish(), prev = cur?.track.id ?? null;
  if (cur && !back && prev !== t.id) past.push(cur.track);
  const mine = cur = {track: t, heard: 0, play: null, by, fans}; ctx = c;
  sound(t, fadeIn, at); remember(c, t);
  if (S.history[0]?.id !== t.id || by.length) S.history.unshift({...t, by});
  nxt = null; media(); render();
  try {
    await done; // сначала реакция на прошлую песню: от неё зависит выбор
    const r = await api("POST", "plays", {track: t.id, prev, by, jump});
    mine.play = r.id; if (cur !== mine) return api("POST", `plays/${r.id}/end`, {heard: mine.heard});
    await pick();
  } catch (e) { sayError(e); }
}
async function forward(auto) {
  const fadeIn = auto ? cfg.fade : 0, q = queued();
  if (q?.soon) { soon.shift(); return start(q.t, {c: ctx, fadeIn}); } // плейлист потом продолжится с того же места
  if (q) return start(q.t, {c: {p: ctx.p, n: q.n}, fadeIn});
  if (auto && ctx && cfg.after === "stop") { ctx = null; playing = false; render(); return toast(L("Плейлист закончился")); }
  if (!nxt && picking) await picking;
  if (!nxt) await pick();
  // песню пропустили в самом начале: берём запасную, которая на неё не похожа
  if (nxt?.alt && !auto && cur?.play && (cur.banned || cur.heard < 30)) nxt = nxt.alt;
  if (nxt) return start(nxt.track, {by: nxt.by, fans: nxt.fans, jump: !!cur, fadeIn});
  pause(); render(); toast(pickError?.message || L("Нечего включить. Проверь жанры в настройках"));
}
function backward() {
  if (el().currentTime > 5 || !past.length) { el().currentTime = 0; lastPos = 0; return tick(); }
  start(past.pop(), {back: true});
}
const seek = s => { lastPos = s; el().currentTime = s; tick(); tellPhone(true); };
function toggle() {
  if (!cur) return forward();
  if (playing) return pause();
  if (!cur.play || !el().track) return start(cur.track, {back: true, c: ctx, at: lastPos < cur.track.duration - 10 ? lastPos : 0});
  cur.retried = cur.leaving = false; stuckMax = 6; // после паузы зависший поток открываем заново быстрее
  resume();
}

// ---------- кнопки мультимедиа, гарнитура, экран блокировки
function media() {
  if (!navigator.mediaSession || !cur) return;
  const t = cur.track;
  navigator.mediaSession.metadata = new MediaMetadata({title: t.title, artist: t.artist, artwork: t.art ? [{src: t.art, sizes: "480x480"}] : []});
}
if (navigator.mediaSession) for (const [k, f] of Object.entries({play: () => playing || toggle(), pause: () => playing && toggle(), nexttrack: () => forward(), previoustrack: backward, seekto: d => seek(d.seekTime)}))
  navigator.mediaSession.setActionHandler(k, d => { f(d); render(); });

// ---------- кирпичики интерфейса
const I = {send: '<path d="M12 15V4M8 7.500L12 3.500l4 4M6 11H5v9h14v-9h-1"/>', pad: '<path d="M7.500 7.500h9a5 5 0 0 1 4.900 4l.8 4a2.600 2.600 0 0 1-4.600 2.100L15.500 15h-7l-2.100 2.600A2.600 2.600 0 0 1 1.800 15.500l.8-4a5 5 0 0 1 4.900-4zM8 10v3M6.500 11.500h3M15 10.500h.01M17 12.500h.01"/>', film: '<path d="M4 10.500h16v8.500H4zM4 10.500l-.6-3L18.800 4.500l.6 3zM8 6.700l1.800 2.700M13 5.700l1.800 2.700"/>', moon: '<path d="M19.500 14.500A8 8 0 0 1 9.500 4.500a8 8 0 1 0 10 10z"/>', grip: '<path d="M5 9h14M5 15h14"/>', gem: '<path d="M7.500 5h9L20.500 10 12 19.500 3.500 10zM3.500 10h17M9.500 10l2.500 9.500 2.500-9.500"/>', star: '<path d="M11 5l1.900 5.100L18 12l-5.100 1.900L11 19l-1.900-5.100L4 12l5.100-1.900zM18.500 3.500v4M16.500 5.500h4"/>', way: '<circle cx="12" cy="12" r="8.500"/><path d="M15.500 8.500l-2 5-5 2 2-5z"/>', dots: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>', ok: '<path d="M5 12.500l4.500 4.500L19 7.500"/>', mix: '<path d="M4 7h3.500l9 10H20M4 17h3.500l2.500-2.800M14 9.600L16.500 7H20M17.500 4.500L20 7l-2.500 2.500M17.500 14.500L20 17l-2.500 2.500"/>', pen: '<path d="M5 19l1-4L16.500 4.500l3 3L9 18z"/>', after: '<path d="M4 6h10M4 11h10M4 16h6M15 13.500v6l5-3z"/>', man: '<circle cx="12" cy="8" r="3.500"/><path d="M5.500 20c.6-4 3-6 6.500-6s5.900 2 6.500 6"/>', bin: '<path d="M5 7h14M10 7V4.500h4V7M7 7l1 12.500h8L17 7"/>', tree: '<path d="M12 3l4.500 5.500h-2.500l4 5h-3l3.500 4.500h-13L9 13.500H6l4-5H7.500zM12 18v3"/>', wmin: '<path d="M5 12h14"/>', wmax: '<path d="M6 6h12v12H6z"/>', wback: '<path d="M5 9h10v10H5zM9 9V5h10v10h-4"/>', wclose: '<path d="M6 6l12 12M18 6 6 18"/>', scan: '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M9 9h6v6H9z"/>', cup: '<path d="M4 9h12v6a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4zM16 10.500h1.500a2.500 2.500 0 0 1 0 5H16M8 3v2.500M12 3v2.500"/>', love: '<path d="M12 20S4 15 4 9.200A4.200 4.200 0 0 1 12 7a4.200 4.200 0 0 1 8 2.200C20 15 12 20 12 20z"/>', pumpkin: '<path d="M12 7C8 4.500 3.500 8 3.500 13S8 21 12 19.500C16 21 20.500 18 20.500 13S16 4.500 12 7zM12 7c0-2 .8-3.200 2.500-4"/><path d="M7.500 11.500l2.500 1.500M16.500 11.500L14 13M8 16l2 .8 2-.8 2 .8 2-.8"/>', eq: '<path d="M6 4v8M6 17v3M12 4v2M12 11v9M18 4v9M18 18v2"/><circle cx="6" cy="14.500" r="2.200"/><circle cx="12" cy="8.500" r="2.200"/><circle cx="18" cy="15.500" r="2.200"/>', home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>', find: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.500 4.500"/>', lib: '<path d="M5 4v16M10 4v16M15 4.500l4 15"/>', set: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>', heart: '<path d="M12 20S4 15 4 9.200A4.200 4.200 0 0 1 12 7a4.200 4.200 0 0 1 8 2.200C20 15 12 20 12 20z"/>', play: '<path d="M8 5l11 7-11 7z"/>', pause: '<path d="M8 6v12M16 6v12" stroke-width="4"/>', next: '<path d="M6 6l9 6-9 6zM18 6v12"/>', prev: '<path d="M18 6l-9 6 9 6zM6 6v12"/>', no: '<circle cx="12" cy="12" r="8"/><path d="M6.500 6.500l11 11"/>', down: '<path d="M6 9l6 6 6-6"/>', plus: '<path d="M12 5v14M5 12h14"/>', look: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>', kbd: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8"/>', box: '<path d="M4 8h16v12H4zM3 4h18v4H3zM10 12h4"/>', info: '<circle cx="12" cy="12" r="8"/><path d="M12 11v5M12 8h.01"/>', vol: '<path d="M4 10v4h4l5 4V6L8 10zM17 9a4 4 0 0 1 0 6"/>', sync: '<path d="M4 11a8 8 0 0 1 14-4l2 2M20 4v5h-5M20 13a8 8 0 0 1-14 4l-2-2M4 20v-5h5"/>', dice: '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M8.500 8.500h.01M15.500 8.500h.01M12 12h.01M8.500 15.500h.01M15.500 15.500h.01" stroke-width="2.800"/>'};
const LOGO = '<img class="mark" src="/web/logo.png" alt="">';
const ic = (n, c = "") => `<svg class="i ${c}" viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`;
const b = (act, v, cls, html, label, off) => `<button data-a="${act}" data-v="${esc(v)}" class="${cls}"${label ? ` aria-label="${esc(label)}" title="${esc(label)}"` : ""}${off ? " disabled" : ""}>${html}</button>`;
const tabB = (act, v, on, n) => `<button class="chip" data-a="${act}" data-v="${esc(v)}" aria-pressed="${on}">${n}</button>`;
// Если у песни нет обложки, рисуем простую в цвете, взятом из названия
function blank(t) {
  let h = 0; for (const c of t.title + t.artist) h = (h * 31 + c.codePointAt(0)) % 360;
  return "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300"><rect width="300" height="300" fill="hsl(${h} 38% 34%)"/><circle cx="${90 + h % 120}" cy="${100 + h % 90}" r="78" fill="hsl(${(h + 45) % 360} 62% 62%)"/><path d="M0 ${210 - h % 40}Q90 160 170 215T300 190V300H0z" fill="hsl(${(h + 320) % 360} 42% 20%)"/></svg>`);
}
const img = t => t ? `<img src="${esc(t.art || blank(t))}" data-id="${esc(t.id)}" alt="" loading="lazy">` : `<span class="noart">${ic("lib")}</span>`;
// Обложка не открылась: пробуем запасные серверы, потом рисуем свою. Удачный адрес запоминаем
function nextArt(x) {
  const t = x.tagName === "IMG" && T.get(x.dataset.id); if (!t) return;
  x.since = 0;
  const n = +(x.dataset.try || 0), hosts = (t.mirrors || "").split(" ").filter(Boolean); if (n > hosts.length) return;
  x.dataset.try = n + 1; x.src = n < hosts.length ? hosts[n] + new URL(t.art).pathname : blank(t);
  if (n === hosts.length && t.art) x.again = Date.now() + 15000; // рисунок временный: настоящую обложку попробуем ещё раз
}
function realArt(x) {
  const t = T.get(x.dataset.id), src = t?.art, i = new Image(); if (!src) return;
  i.onload = () => { if (x.isConnected && x.dataset.id === t.id) x.src = src; };
  i.onerror = () => { x.again = Date.now() + 60000; }; i.src = src;
}
document.addEventListener("error", e => nextArt(e.target), true);
setInterval(() => { // сервер молчит дольше 4 секунд: не ждём его
  for (const x of $$("img[data-id]")) {
    const r = x.getBoundingClientRect();
    if (x.again && Date.now() > x.again && r.width) { x.again = 0; realArt(x); }
    if (x.complete || !r.width || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) x.since = 0;
    else if (!x.since) x.since = Date.now(); else if (Date.now() - x.since > 4000) nextArt(x);
  }
}, 1000);
document.addEventListener("load", e => { const x = e.target, t = x.tagName === "IMG" && x.dataset.try && T.get(x.dataset.id); if (t && !x.src.startsWith("data:")) t.art = x.src; }, true);
const two = (t, sub) => `<span><b class="el">${esc(t.title)}</b><span class="el m s">${esc(sub || t.artist)}</span></span>`;
const count = p => `<span><b class="el">${esc(p.name)}</b><span class="el m s">${L("Песен:")} ${p.tracks.length}</span></span>`;
const playB = () => b("toggle", "", "play", ic(playing ? "pause" : "play", playing ? "" : "f"), playing ? L("Пауза") : L("Играть"));
const like = t => { const on = has(S.liked, t.id); return b("like", t.id, "ib " + (on ? "on" : ""), ic("heart", on ? "f" : ""), on ? L("Убрать из любимого") : L("В любимое")); };
const add = t => b("add", t.id, "ib", ic("plus"), L("Добавить в плейлист"));
const ctl = last => `<div class="ctl">${b("ban", "", "ib", ic("no"), L("Больше не включать"), !cur)}${b("prev", "", "ib", ic("prev", "f"), L("Предыдущая"), !cur)}${playB()}${b("next", "", "ib", ic("next", "f"), L("Следующая"))}${last || (cur ? like(cur.track) : b("", "", "ib", ic("heart"), L("В любимое"), true))}</div>`;
const bar = () => `<div class="time"><span data-t="cur"></span><input type="range" data-t="seek" min="0" max="${cur?.track.duration || 1}" aria-label="${L("Позиция в песне")}" ${cur ? "" : "disabled"}><span>${fmt(cur?.track.duration || 0)}</span></div>`;
const beat = '<i class="beat"><i></i><i></i><i></i></i>';
const dots = t => b("song", t.id, "ib", ic("dots", "f"), L("Ещё"));
const putB = t => { const on = has(list(view.to).tracks, t.id); return b("put", t.id, "ib " + (on ? "on" : ""), ic(on ? "ok" : "plus"), on ? L("Убрать из плейлиста") : L("Добавить в плейлист")); };
const row1 = (t, act = "play", v = t.id, sub, more = "") => `<li class="tr ${t.id === cur?.track.id ? "on" : ""}">${b(act, v, "", (t.id === cur?.track.id ? `<span class="pic">${img(t)}${beat}</span>` : img(t)) + two(t, sub))}${more}${view.v === "find" && list(view.to) ? putB(t) : like(t) + dots(t)}</li>`;
// Другу уходит название и ссылка: она открывается у всех, даже без Offloop
async function share(t) {
  const text = `${t.artist} - ${t.title}\n` + (t.link || "https://music.youtube.com/watch?v=" + t.id.replace(/^yt:/, ""));
  if (phone) return phone.share(text);
  await navigator.clipboard.writeText(text);
  toast(L("Название и ссылка скопированы, вставь их в сообщение"));
}
const sendB = t => b("share", t.id, "ib", ic("send"), L("Поделиться"));
const link = t => t.link?.startsWith("https://music.youtube.com/") ? `<a class="src" href="${esc(t.link)}" target="_blank" rel="noreferrer">${L("Открыть в YouTube Music")}</a>` : "";
const found2 = by => (by || []).find(k => FIND[k]);
const fans = n => n ? `. ${L("Слушателей:")} ${new Intl.NumberFormat(document.documentElement.lang, {notation: "compact"}).format(n)}` : "";
const people = s => { // «176K» из ответа YouTube словами языка приложения
  const m = /^([\d.,]+)\s*([KMB]?)$/.exec(s || ""); if (!m) return s || "";
  return new Intl.NumberFormat(document.documentElement.lang, {notation: "compact", maximumFractionDigits: 1}).format(m[1].replace(/,/g, "") * {"": 1, K: 1e3, M: 1e6, B: 1e9}[m[2]]);
};
const playsFrom = p => p?.kind === "near" ? esc(p.name) : (p?.kind === "artist" ? L("Артист «") : p?.kind === "album" ? L("Альбом «") : L("Плейлист «")) + esc(p?.name) + L("»"); // откуда играет очередь
const why = n => found2(n.by) ? FIND[found2(n.by)][1] + fans(n.fans) : n.by.includes("holiday") ? L("Праздничная песня") : n.by.includes("try") ? L("Эксперимент: другой жанр") : n.to ? `${L("Похожа на «")}${n.to}${L("»")}` : n.by.length ? L("Похожая песня") : L("Новая для тебя");

// Что осталось в плейлисте, который играет: [песня, место]. В конце он может пойти по кругу
function ahead() {
  const p = ctx && list(ctx.p), l = p ? p.tracks.map((t, n) => [t, n]).filter(([t]) => !has(S.banned, t.id)) : [], rest = l.filter(x => x[1] > ctx.n);
  return rest.length || cfg.after !== "loop" ? rest : l;
}
function nextCard() { // правая колонка на ПК: несколько ближайших песен
  const rest = ahead(), near = [...soon.map((t, n) => [t, "jump", n]), ...rest.map(([t, n]) => [t, "plplay", ctx.p + ":" + n])].slice(0, 4);
  if (!near.length) return surprise();
  return `<div class="next up4"><p class="m s">${soon.length ? L("Ты попросил") : playsFrom(list(ctx.p))}</p><ul>${near.map(([t, act, v]) => `<li class="tr">${b(act, v, "", img(t) + two(t))}</li>`).join("")}</ul><div class="lk">${b("queue", "", "", L("Вся очередь"))}${rest.length ? b("wow", "", "", L("Лучше удиви меня")) : ""}</div></div>`;
}
function surprise() {
  if (pickError) return `<div class="next"><p>${pickError.name === "empty" ? L("Новых песен не осталось: проверь жанры и срок повтора.") : esc(pickError.message)}</p><div class="lk">${b("repick", "", "", L("Попробовать снова"))}${b("sec", "wow", "", L("Настройки"))}</div></div>`;
  const face = nxt && peek ? img(nxt.track) + two(nxt.track) : `<div class="q ${nxt ? "" : "roll"}">${ic(fest ? (FEST[fest] || FIND[fest])[0] : "dice")}</div><span><b class="w6">${nxt?.by.includes("try") ? L("Что-то этакое") : L("Сюрприз")}</b><span class="m s blk">${nxt ? esc(why(nxt)) : L("Подбираю…")}</span></span>`;
  return `<div class="next"><div class="row">${face}</div>${nxt && peek ? `<p class="m s keep">${esc(why(nxt))}</p>` : ""}<div class="lk">${b("peek", "", "", peek ? L("Спрятать") : L("Подсмотреть"), "", !nxt)}${b("other", "", "", L("Взять другую"), "", !nxt)}${fest ? b("nofest", "", "", L("Обычные песни")) : ""}</div></div>`;
}

// ---------- карточка песни: сведения, артист, текст
let about = {id: "", facts: null, artist: null, lyrics: null};
const quiet = p => p.catch(e => ({error: e.message || L("Не получилось")}));
const artistOf = id => api("GET", `artists/${encodeURIComponent(id)}?lang=${document.documentElement.lang}`).then(a => { know(a.tracks); return a; });
function loadAbout(t) {
  if (about.id !== t.id) {
    const mine = about = {id: t.id, facts: null, artist: t.artist_id ? null : {}, lyrics: null}, put = k => v => { mine[k] = v; if (about === mine) render(); };
    view.more = false; if (view.card === "text") view.card = ""; // у новой песни текста может не быть: решим, когда узнаем
    quiet(api("GET", `tracks/${encodeURIComponent(t.id)}/facts`)).then(put("facts"));
    if (t.artist_id) quiet(artistOf(t.artist_id)).then(put("artist"));
  }
  if (!about.asked) {
    const mine = about; mine.asked = true;
    quiet(api("GET", `tracks/${encodeURIComponent(t.id)}/lyrics`)).then(v => { mine.lyrics = v; if (about === mine) render(); });
  }
}
// Какая вкладка открыта. Пока человек не выбрал сам: текст, а если его нет, сведения
const cardNow = () => view.card || (!about.lyrics || about.lyrics.lines?.length || about.lyrics.text ? "text" : "info");
function queueCard() {
  const p = ctx && list(ctx.p), rest = ahead();
  const asked = soon.length ? `<h2>${L("Ты попросил")}</h2><ul class="soon">${soon.map((t, n) => `<li class="tr">${b("grip", n, "grip", ic("grip"), `${L("Передвинуть:")} ${t.title}`)}${b("jump", n, "", img(t) + two(t))}${b("unsoon", n, "ib", ic("wclose"), L("Убрать"))}</li>`).join("")}</ul>` : "";
  return asked + (rest.length ? `<h2>${playsFrom(p)}</h2><ul>${rest.slice(0, 30).map(([t, n]) => `<li class="tr">${b("plplay", p.id + ":" + n, "", img(t) + two(t))}${dots(t)}</li>`).join("")}</ul>${rest.length > 30 ? `<p class="m s">${L("И ещё песен:")} ${rest.length - 30}</p>` : ""}<div class="lk">${b("wow", "", "", L("Лучше удиви меня"))}</div>` : `${asked ? `<h2>${L("Потом")}</h2>` : ""}${surprise()}`)
    + (asked ? "" : `<p class="m s" style="margin-top:14px">${L("Чтобы песня сыграла следующей, нажми у неё три точки и «Включить следующей».")}</p>`);
}
// Строка, которая звучит сейчас: на телефоне видна под кнопками
const lineAt = () => about.lyrics?.lines?.findLast(l => l[0] <= el().currentTime + 0.25)?.[1] || "♪";
const face = (x, act, cls) => `<button class="${cls}" data-a="${act}" data-v="${esc(x.id)}">${x.art ? `<img src="${esc(x.art)}" alt="" loading="lazy">` : `<span class="noart">${ic("lib")}</span>`}<span class="el">${esc(x.title)}</span></button>`;
const similar = a => a.similar?.length ? `<h2>${L("Похожие артисты")}</h2><div class="faces">${a.similar.slice(0, 10).map(x => face(x, "artist", "face")).join("")}</div>` : "";
const long = text => text ? `<p class="m about ${view.more ? "" : "cut"}">${esc(text)}</p>${text.length > 220 ? `<div class="lk">${b("more", "", "", view.more ? L("Свернуть") : L("Читать дальше"))}</div>` : ""}` : "";
const load3 = '<div class="wait"><i></i><i></i><i></i></div>';
const CARD = {
  next: () => queueCard(),
  info(t) {
    const f = about.facts, a = about.artist, facts = f && [[L("Альбом"), f.album], [L("Год"), f.year], [L("Жанр"), f.genres?.join(", ") || GENRE[t.genre]], [L("Длина"), fmt(t.duration)]].filter(x => x[1]);
    return (!f ? load3 : `<dl>${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>${f.error ? `<p class="m s">${L("Альбом и год сейчас не загрузились.")}</p>` : ""}`)
      + (!a ? load3 : a.name ? `<div class="who">${a.art ? `<img src="${esc(a.art)}" alt="">` : ""}<div><b class="big1">${esc(a.name)}</b>${a.listeners ? `<span class="m s blk">${L("Слушателей в месяц:")} ${esc(people(a.listeners))}</span>` : ""}${b("artist", a.id, "chip", L("Все песни"))}</div></div>${long(a.about)}${similar(a)}` : "")
      + `<p class="s">${link(t)}</p>`;
  },
  text() {
    const l = about.lyrics;
    if (!l) return load3;
    if (l.error) return `<p class="empty">${esc(l.error)}</p>`;
    if (l.instrumental) return `<p class="empty">${L("В этой песне нет слов.")}</p>`;
    if (l.lines?.length) return `<div class="lines">${l.lines.map(([at, x]) => b("line", at, "", esc(x) || "♪")).join("")}</div>`;
    return l.text ? `<p class="plain">${esc(l.text)}</p>` : `<p class="empty">${L("Текста этой песни в открытой базе LRCLIB нет.")}</p>`;
  }
};
const cardTabs = () => `<div class="chips">${[["text", L("Текст")], ["next", L("Очередь")], ["info", L("О песне")]].map(([k, n]) => tabB("card", k, cardNow() === k, n)).join("")}</div>`;
let lineNow = -1, handsOn = 0;
function followText() { // подсветка строки, которая звучит сейчас
  const one = view.full && $("[data-t=nowline]"), now = one && lineAt();
  if (one && one.textContent !== now) { one.textContent = now; move(one, [{opacity: 0, transform: "translateY(8px)"}, {opacity: 1, transform: "none"}], 260); }
  const box = view.full && cardNow() === "text" && $(".lines"); if (!box) return;
  const pos = el().currentTime + 0.25, n = about.lyrics.lines.findLastIndex(l => l[0] <= pos);
  if (n === lineNow && (n < 0 || box.children[n]?.className)) return;
  lineNow = n; [...box.children].forEach((e, i) => e.className = i === n ? "now" : "");
  if (n >= 0 && Date.now() - handsOn > 4000) { // двигаем только сам список, иначе съезжает вся карточка
    const pane = small.matches ? $(".full") : $(".panel"), line = box.children[n].getBoundingClientRect(), p = pane.getBoundingClientRect();
    pane.scrollBy({top: line.top - p.top - p.height * 0.4, behavior: calm() ? "auto" : "smooth"});
  }
}
for (const k of ["wheel", "touchmove"]) document.addEventListener(k, () => handsOn = Date.now(), {passive: true});

// ---------- движение. Решает переключатель в настройках: автор просил анимации, хотя в Windows они выключены
const calm = () => !cfg.motion;
// Появление само заканчивается обычным видом, таймер ему не нужен: на медленном телефоне он обрывал бы показ
const move = (e, frames, ms = 280, delay = 0, fill = "backwards") => e && !calm() ? e.animate(frames, {duration: ms, delay, easing: "cubic-bezier(.2,.8,.2,1)", fill}) : null;
// Исчезновение: спрятать, когда закончится. При погашенном экране оно не закончится, поэтому есть запас
function after(x, then) {
  let done = false; const end = () => { if (!done) { done = true; then(); x?.cancel(); } };
  if (x) { x.onfinish = end; setTimeout(end, 1500); } else end();
}
const rise = l => [...l].slice(0, 14).forEach((e, i) => move(e, [{opacity: 0, transform: "translateY(18px)"}, {opacity: 1, transform: "none"}], 340, i * 30));
const pop = e => move(e, [{transform: "scale(1)"}, {transform: "scale(1.35)"}, {transform: "scale(1)"}], 360);
const swap = e => move(e, [{opacity: 0, transform: "scale(.88)"}, {opacity: 1, transform: "none"}], 420);
const fly = (a, b) => ({transformOrigin: "0 0", transform: `translate(${a.x - b.x}px,${a.y - b.y}px) scale(${a.width / b.width})`});
function showFull(full, on, from) { // обложка вырастает из маленькой и возвращается в неё, одинаково на ПК и телефоне
  if (!!full.on === on) return;
  full.on = on;
  const drop = full.drop || 0; full.drop = 0;
  if (on) full.hidden = false;
  const pic = $(".cover", full), big = pic?.getBoundingClientRect(), can = from?.width && big?.width;
  if (on) {
    full.style.transform = "";
    move(full, [{opacity: 0}, {opacity: 1}], 300);
    if (can) move(pic, [fly(from, big), {transformOrigin: "0 0", transform: "none"}], 460);
    rise($$(".tt,.con,.tabc,.panel", full));
  } else if (drop) after(move(full, [{transform: `translateY(${drop}px)`}, {transform: "translateY(100%)"}], 240, 0, "both"), () => { full.hidden = !full.on; full.style.transform = ""; });
  else {
    if (can) after(move(pic, [{transformOrigin: "0 0", transform: "none"}, fly(from, big)], 300, 0, "both"), () => {});
    after(move(full, [{opacity: 1}, {opacity: 0}], 300, 0, "both"), () => { full.hidden = !full.on; });
  }
}
// Размытый фон: крошечная копия обложки, растянутая на экран. Настоящее размытие телефону не по силам
function backdrop(box, src) {
  if (box.src === src) return;
  box.src = src;
  const x = new Image();
  x.onload = () => {
    if (box.src !== src) return;
    const tiny = document.createElement("canvas"), c = document.createElement("canvas"); tiny.width = tiny.height = 6; c.width = c.height = 64;
    const t = tiny.getContext("2d"), g = c.getContext("2d"); t.imageSmoothingQuality = g.imageSmoothingQuality = "high";
    t.drawImage(x, 0, 0, 6, 6); g.drawImage(tiny, 0, 0, 64, 64);
    box.replaceChildren(c);
  };
  x.src = src;
}

// ---------- жесты на телефоне: карточку можно смахнуть вниз, песню вбок, мини-плеер вверх
let drag = null;
document.addEventListener("touchstart", e => {
  drag = null;
  const x = e.target, full = $(".full");
  if (!small.matches || e.touches.length > 1 || x.matches("input") || x.closest(".grip")) return;
  const zone = x.closest(".mini") || (x.closest(".full") && (x.closest(".cover") || full.scrollTop <= 0) ? full : null);
  if (zone) drag = {zone, mini: zone !== full, cover: !!x.closest(".cover,.mini"), x: e.touches[0].clientX, y: e.touches[0].clientY, at: Date.now(), dir: "", d: 0};
}, {passive: true});
document.addEventListener("touchmove", e => {
  if (!drag) return;
  const dx = e.touches[0].clientX - drag.x, dy = e.touches[0].clientY - drag.y, g = drag;
  if (!g.dir) {
    if (Math.hypot(dx, dy) < 9) return;
    g.dir = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
    if (g.dir === "x" ? !g.cover : g.mini ? dy > 0 : dy < 0 || $(".full").scrollTop > 0) { drag = null; return; } // это обычная прокрутка
    g.what = g.dir === "y" ? (g.mini ? null : g.zone) : $(g.mini ? ".np" : ".cover", g.zone);
  }
  if (e.cancelable) e.preventDefault();
  g.d = g.dir === "x" ? dx : dy;
  if (g.what) g.what.style.transform = g.dir === "x" ? `translateX(${dx}px)` : `translateY(${Math.max(0, dy)}px)`;
}, {passive: false});
function release(e) {
  const g = drag; drag = null;
  if (!g?.dir) return;
  const far = e.type === "touchend" && (Math.abs(g.d) > 90 || (Math.abs(g.d) > 30 && Date.now() - g.at < 250)), was = g.what?.style.transform;
  if (g.dir === "y" && far && (g.mini ? g.d < 0 : g.d > 0)) { if (!g.mini) g.zone.drop = g.d; return act("full"); }
  if (g.what) { g.what.style.transform = ""; if (!far) move(g.what, [{transform: was}, {transform: "none"}], 260); }
  if (g.dir === "x" && far) act(g.d < 0 ? "next" : "prev");
}
document.addEventListener("touchend", release); document.addEventListener("touchcancel", release);

// ---------- очередь: песни, которые попросили, можно переставить за ручку мышью, пальцем или стрелками
let held = null;
function place(from, to) {
  if (to < 0 || to >= soon.length || from === to) return false;
  const [t] = soon.splice(from, 1); soon.splice(to, 0, t); return true;
}
document.addEventListener("pointerdown", e => {
  const g = e.target.closest?.(".grip"); if (!g || e.button) return;
  const li = g.closest("li"), all = [...li.parentElement.children], n = all.indexOf(li);
  held = {li, all, from: n, to: n, y: e.clientY, tall: li.offsetHeight}; g.setPointerCapture(e.pointerId); li.classList.add("held");
});
document.addEventListener("pointermove", e => {
  if (!held) return;
  const h = held, d = e.clientY - h.y;
  h.to = Math.max(0, Math.min(h.all.length - 1, h.from + Math.round(d / h.tall)));
  h.all.forEach((x, i) => x.style.transform = x === h.li ? `translateY(${d}px)` : i > h.from && i <= h.to ? `translateY(${-h.tall}px)` : i < h.from && i >= h.to ? `translateY(${h.tall}px)` : "");
});
function dropped(e) {
  if (!held) return;
  const h = held; held = null; h.li.classList.remove("held"); h.all.forEach(x => x.style.transform = "");
  if (e.type === "pointerup") place(h.from, h.to);
  render();
}
document.addEventListener("pointerup", dropped); document.addEventListener("pointercancel", dropped);
document.addEventListener("keydown", e => {
  const g = e.target.closest?.(".grip"), d = {ArrowUp: -1, ArrowDown: 1}[e.code]; if (!g || !d) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const n = +g.dataset.v; if (place(n, n + d)) { render(); $(`.grip[data-v="${n + d}"]`)?.focus(); }
}, true);

// ---------- артисты, которых приложение не включает само
const isBarred = id => S.barred.some(x => x.id === id);
const barB = id => isBarred(id) ? b("unbar", id, "chip tall ico", ic("no") + L("Снова включать артиста")) : b("bar", id, "chip tall ico", ic("no") + L("Не включать артиста"));

// ---------- страницы
const uniq = l => [...new Map([...l].reverse().map(t => [t.id, t])).values()].reverse();
const WORLDS = ["game", "screen"]; // музыка из игр и из кино, доступна весь год
// «Удиви меня» главный, за ним праздник, если он сейчас идёт, потом постоянные ответвления
const round = (k, icon, name, about) => { const on = fest === k; return `<button class="round" data-a="${on ? "nofest" : "fest"}" data-v="${k}" aria-pressed="${on}" title="${esc(on ? L("Вернуть обычные песни") : about)}"><span class="${on && picking && !nxt ? "seek" : ""}">${ART["c-" + k] ? art("c-" + k, "") : ic(icon)}</span>${on && picking && !nxt ? L("Ищу…") : name}</button>`; };
function rounds(main) {
  const day = cfg.holidays && S.holiday, f = FEST[day];
  return `<div class="rounds">${main ? `<button class="round first" data-a="wow" data-v="" title="${L("Песня, которой ты не ждёшь, и никаких повторов по кругу")}"><span>${ic("play", "f")}</span>${L("Удиви меня")}</button>` : ""}${f ? round(day, f[0], f[1], f[2]) : ""}${round("any", "way", L("Открытия"), L("Малоизвестные артисты и новинки, которых ты ещё не слышал"))}${WORLDS.map(k => round(k, FIND[k][0], FIND[k][3], FIND[k][1])).join("")}</div>`;
}
// ---------- подборка недели
let week; // {id, day, heard}, сами песни лежат в made под тем же id. null: вкус ещё не известен, вместо подборки большая карточка «Удиви меня»
const monday = () => { const d = new Date(); d.setDate(d.getDate() - (d.getDay() + 6) % 7); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const loadWeek = () => api("GET", "week").then(r => {
  if (!r.tracks.length) { week = null; return render(); }
  const id = "week-" + r.day; week = {id, day: r.day, heard: r.heard};
  if (!made[id]) record(id, L("Подборка недели"), know(r.tracks), {kind: "week"}); // уже играющий список не меняется под ногами
  render();
}).catch(() => { week ??= null; render(); });
const weekHeard = () => made[week.id].tracks.filter(t => week.heard.includes(t.id) || has(S.history, t.id));
function weekFrom() { // откуда продолжить: где остановились, иначе первая непрослушанная
  const l = made[week.id].tracks, at = l.findIndex(t => t.id === S.resume?.find(r => r.id === week.id)?.at);
  if (at >= 0) return at;
  const done = weekHeard(); return Math.max(0, l.findIndex(t => !done.includes(t)));
}
const weekPlay = () => { const n = weekHeard().length, on = ctx?.p === week.id && playing; return b("week", "", "btn", ic(on ? "pause" : "play", "f") + (on ? L("Пауза") : n && n < made[week.id].tracks.length ? L("Продолжить") : L("Слушать"))); };
const weekSaid = () => { const n = weekHeard().length, all = made[week.id].tracks.length; return n ? `${L("Прослушано")} ${n} ${L("из")} ${all}. ${L("В понедельник будет новая")}` : `${L("Новые песни под твой вкус:")} ${all}. ${L("В понедельник будет новая")}`; };
function wall() {
  if (!week) return "";
  const l = [...new Map(made[week.id].tracks.filter(t => t.art).map(t => [t.art, t])).values()].slice(0, 12);
  return `<section class="wall"><div class="cov" aria-hidden="true">${l.map(img).join("")}</div><div class="over"><h2>${L("Подборка недели")}</h2><p>${weekSaid()}</p><div class="foot">${weekPlay()}${b("weekly", "", "chip tall", L("Список"))}${b("keep", week.id, "chip tall save", L("В плейлисты"))}</div></div></section>`;
}
const kofi = (cls, text) => `<a class="${cls}" href="${KOFI}" target="_blank" rel="noreferrer" data-a="thanked">${ic("cup")}${text}</a>`;
// Просьба о поддержке: один раз, когда приложением пользуются хотя бы две недели
const support = () => S.days < 14 || cfg.thanked ? "" : `<div class="ask"><div><b>${L("Offloop с тобой уже больше двух недель")}</b><p class="m s">${L("Он бесплатный и без рекламы. Если нравится, поддержи проект чашкой кофе.")}</p></div><div class="chips">${kofi("btn", L("Поддержать"))}${b("thanked", "", "chip tall", L("Не сейчас"))}</div></div>`;
const mixShelf = (l, six) => `<div class="shelf ${six ? "six" : ""}">${l.map(k => b("mix", k, "cv", `<span class="swirl">${swirl(k)}</span><span><b class="el">${TOPIC[k][0]}</b><span class="el m s">${TOPIC[k][1]}</span></span>`)).join("")}</div>`;
const whoShelf = l => `<div class="faces">${l.map(a => face({id: a.id, title: a.name, art: a.art}, "artist", "face")).join("")}</div>`;
const LIST = r => r.own ? L("Плейлист") : {album: L("Альбом"), artist: L("Артист"), mix: L("Микс"), week: L("Подборка")}[r.kind] || L("Подборка");
const PAGE = {
  home() {
    const h = new Date().getHours(), hi = h < 5 ? L("Доброй ночи") : h < 12 ? L("Доброе утро") : h < 18 ? L("Добрый день") : L("Добрый вечер");
    const recent = uniq(S.history).filter(t => !has(S.banned, t.id)).slice(0, 6), news = fresh.filter(t => !has(S.history, t.id) && !has(S.banned, t.id) && !(week && has(made[week.id].tracks, t.id))).slice(0, 8), first = !S.history.length, early = week === null;
    const part = {
      week: wall,
      wow: () => (early ? `<div class="wow"><div class="q plate">${LOGO}</div><div><h2>${L("Удиви меня")}</h2><p class="m">${L("Песня, которой ты не ждёшь, и никаких повторов по кругу")}</p>${b("wow", "", "btn", ic("play", "f") + L("Включить"))}</div></div>` : "") + rounds(!early) + (first ? `<h2>${L("Что тебе обычно нравится?")}</h2><p class="m">${L("Можно выбрать несколько жанров или сразу нажать «Включить».")}</p><div class="chips" style="margin-top:12px">${S.genres.map(g => tabB("love", g, cfg.love.includes(g), GENRE[g])).join("")}</div>` : ""),
      cont: () => { const l = unfinished(); return l.length ? `<h2>${L("Продолжить")}</h2><div class="two2">${l.map(r => b("resume", r.id, "bigc", `<span class="np">${mosaic(r.tracks)}<span><b class="el">${esc(r.name)}</b><span class="el m s">${LIST(r)}. ${L("Песня")} ${r.n + 1} ${L("из")} ${r.tracks.length}</span></span></span><span class="go">${ic("play", "f")}</span>`, `${L("Продолжить:")} ${r.name}`)).join("")}</div>` : ""; },
      mixes: () => first ? "" : `<h2>${L("Миксы на сегодня")}</h2>${mixShelf(shelfs.mixes.slice(0, 6), true)}`,
      who: () => shelfs.artists.length ? `<h2>${L("Часто слушаешь")}</h2><div class="line1">${whoShelf(shelfs.artists)}</div>` : "",
      recent: () => recent.length ? `<h2 class="hd2">${L("Недавно играло")}${b("hist", "", "m s", L("Вся история"))}</h2><div class="tiles">${recent.map(t => b("play", t.id, "tile", img(t) + `<span class="el">${esc(t.title)}</span>`)).join("")}</div>` : "",
      fresh: () => news.length ? `<h2 class="hd2">${L("Новое для тебя")}${b("allfresh", "", "chip ico", ic("play", "f") + L("Слушать всё"))}</h2><div class="shelf">${news.map(t => b("play", t.id, "cv", img(t) + two(t) + (t.to ? `<span class="el m s">${L("Похожа на «")}${esc(t.to)}${L("»")}</span>` : ""))).join("")}</div>` : "",
      pls: () => S.playlists.length ? `<h2>${L("Твои плейлисты")}</h2><div class="shelf">${S.playlists.map(p => b("pl", p.id, "cv", img(p.tracks[0]) + count(p))).join("")}</div>` : ""};
    return `<h1>${hi}</h1>` + upCard() + (U.version ? "" : support()) + cfg.home.filter(x => x[1]).map(x => part[x[0]]()).join("");
  },
  find: () => `<h1>${L("Поиск")}</h1><label class="find">${ic("find")}<input data-t="q" placeholder="${L("Песня или артист")}" aria-label="${L("Поиск музыки")}" autocomplete="off" maxlength="200">${b("clr", "q", "ib clr", ic("wclose"), L("Очистить"))}</label><div data-t="res" aria-live="polite"></div>`,
  lib() {
    const t = view.tab, all = t === "all", part = (k, title, sub, html) => all || t === k ? (all ? `<h2 class="hd2">${title}${sub ? `<span class="m s">${sub}</span>` : ""}</h2>` : "") + html : "";
    const big = (k, name, tracks, empty) => `<div class="bigc">${b("tab", k, "np", mosaic(tracks) + `<span><b class="el">${name}</b><span class="el m s">${tracks.length ? `${L("Песен:")} ${tracks.length}` : empty}</span></span>`)}${tracks.length ? b("all", k, "go", ic("play", "f"), `${L("Слушать:")} ${name}`) : ""}</div>`;
    const lists = [...S.playlists].reverse(), tabs = [["all", L("Всё")], ["mix", L("Миксы")], ["pl", L("Плейлисты")], ["who", L("Артисты")], ["like", L("Любимое")], ["hist", L("История")]];
    return `<div class="top2"><h1>${L("Медиатека")}</h1><div class="chips">${b("bring", "", "chip tall ico", ic("lib") + L("Перенести по ссылке"))}${b("newpl", "", "btn", ic("plus") + L("Новый плейлист"))}</div></div><div class="chips tabs2">${tabs.map(([k, n]) => tabB("tab", k, t === k, n)).join("")}</div>`
      + (all ? `<div class="two2">${big("like", L("Любимое"), S.liked, L("Нажми на сердце у песни"))}${big("hist", L("История"), uniq(S.history), L("Пока пусто"))}</div>` : "")
      + part("mix", L("Миксы Offloop"), L("Собраны под твой вкус"), mixShelf(all ? shelfs.mixes.slice(0, 6) : shelfs.mixes, all))
      + part("pl", L("Твои плейлисты"), "", lists.length ? `<div class="shelf">${lists.map(p => b("pl", p.id, "cv", mosaic(p.tracks) + count(p))).join("")}</div>` : `<p class="empty">${L("Пока пусто. Песню можно добавить в плейлист кнопкой с плюсом.")}</p>`)
      + (all && !shelfs.artists.length ? "" : part("who", L("Часто слушаешь"), "", shelfs.artists.length ? whoShelf(shelfs.artists) : `<p class="empty">${L("Здесь появятся артисты, которых ты слушаешь чаще всего.")}</p>`))
      + (t === "like" ? (S.liked.length ? `<ul>${S.liked.map(x => row1(x)).join("")}</ul>` : `<p class="empty">${L("Нажми на сердце у песни, и она появится здесь.")}</p>`) : "")
      + (t === "hist" ? (S.history.length ? `<ul>${S.history.slice(0, 100).map(x => row1(x, "play", x.id, [x.artist, ...(x.by.length > 1 ? x.by.filter(k => k !== "holiday") : x.by).map(k => WHY[k]).filter(Boolean)].join(", "))).join("")}</ul>` : `<p class="empty">${L("Здесь появится всё, что уже играло.")}</p>`) : "");
  },
  week() {
    if (!week) return b("unweek", "", "backb", ic("down", "left") + L("Назад")) + load3;
    const x = made[week.id];
    return b("unweek", "", "backb", ic("down", "left") + L("Назад")) + `<div class="hero">${mosaic(x.tracks)}<div><h1>${L("Подборка недели")}</h1><p class="m" style="margin:4px 0 12px">${weekSaid()}</p><div class="chips">${weekPlay()}${b("keep", week.id, "chip tall", L("Сохранить как плейлист"))}</div></div></div><ul>${x.tracks.map((t, n) => row1(t, "plplay", `${week.id}:${n}`)).join("")}</ul>`;
  },
  mix() {
    const k = view.p, x = made["mix-" + k], state = mixing[k], ready = x?.tracks.length;
    return b("unmix", "", "backb", ic("down", "left") + L("Назад")) + `<div class="hero"><span class="swirl">${swirl(k)}</span><div><h1>${TOPIC[k][0]}</h1><p class="m" style="margin:4px 0 12px">${TOPIC[k][1]}</p><div class="chips">${b("plplay", `mix-${k}:0`, "btn", ic("play", "f") + L("Слушать"), "", !ready)}${ready ? b("keepmix", k, "chip tall", L("Сохранить как плейлист")) + b("again", k, "chip tall", L("Другие песни"), "", state === "busy") : ""}</div></div></div>`
      + (state === "busy" ? load3 : state ? `<p class="empty">${esc(state)}</p>` : "")
      + (ready ? `<ul>${x.tracks.map((t, n) => row1(t, "plplay", `mix-${k}:${n}`)).join("")}</ul>` : x && !state ? `<p class="empty">${L("Подходящих песен не нашлось. Попробуй позже.")}</p>` : "");
  },
  artist() {
    const a = view.artist, back = b("back", "", "backb", ic("down", "left") + L("Назад"));
    if (!a?.name) return back + (a?.error ? `<p class="empty">${esc(a.error)}</p>` : load3);
    const top = [a.listeners && `${L("Слушателей в месяц:")} ${esc(people(a.listeners))}`, a.heard && `${L("Ты слушал песен:")} ${a.heard}`].filter(Boolean).join(". "), n = a.tracks.length, all = a.releases || [], last = all[0];
    const songs = n ? `<section class="pop"><h2>${L("Популярное")}</h2><ol>${a.tracks.slice(0, view.songs ? 50 : 6).map(t => row1(t)).join("")}</ol>${n > 6 ? b("songs", "", "chip", view.songs ? L("Свернуть") : L("Показать все")) : ""}</section>` : "";
    const news = last ? `<section class="last"><h2>${last.year >= new Date().getFullYear() - 1 ? L("Свежее") : L("Последний релиз")}</h2><div class="bigc">${b("album", last.id, "np", pic(last) + `<span><b class="el">${esc(last.title)}</b><span class="el m s">${relKind(last)}</span></span>`)}${b("playalbum", last.id, "go", ic("play", "f"), `${L("Слушать:")} ${last.title}`)}</div></section>` : "";
    const about = a.about ? `<section><h2>${L("Об артисте")}</h2>${long(a.about)}</section>` : "";
    return back + `<div class="plh who2">${glow(a.art)}${a.art ? `<img src="${esc(a.art)}" alt="">` : `<span class="noart">${ic("man")}</span>`}<div><h1>${esc(a.name)}</h1><p class="m">${top}</p><div class="chips">${b("playwho", "", "btn", ic("play", "f") + L("Слушать"), "", !n)}${b("mixwho", "", "chip tall ico", ic("mix") + L("Вперемешку"), "", n < 2)}${a.similar?.length ? b("nearwho", "", "chip tall ico", ic("way") + (view.near ? L("Подбираю…") : L("Похожее")), L("Песни похожих артистов"), view.near) : ""}${barB(a.id)}</div></div></div>`
      + `<div class="acol ${songs && (news || about) ? "" : "solo"}">${songs}${news}${about}</div>`
      + (all.length > 1 ? `<h2>${L("Альбомы и синглы")}</h2><div class="shelf">${all.slice(0, view.discs ? 99 : 12).map(r => b("album", r.id, "cv", pic(r) + `<span><b class="el">${esc(r.title)}</b><span class="el m s">${relKind(r)}</span></span>`)).join("")}</div>${all.length > 12 && !view.discs ? `<div style="margin-top:14px">${b("discs", "", "chip", L("Показать все"))}</div>` : ""}` : "") + similar(a);
  },
  album() {
    const x = made["alb-" + view.album.id], a = x || view.album, back = b("unalbum", "", "backb", ic("down", "left") + esc(view.artist?.name || L("Назад")));
    const n = x?.tracks.length, min = Math.round((x?.tracks || []).reduce((s, t) => s + t.duration, 0) / 60);
    return back + `<div class="plh">${glow(a.art)}${pic(a)}<div><span class="s m">${relKind(a)}</span><h1>${esc(a.title)}</h1><p class="m">${esc(a.artist || view.artist?.name || "")}${n ? `. ${L("Песен:")} ${n}, ${Math.max(1, min)} ${L("мин")}` : ""}</p><div class="chips">${b("playalbum", view.album.id, "btn", ic("play", "f") + L("Слушать"), "", !n)}${b("shuffle", "alb-" + view.album.id, "chip tall ico", ic("mix") + L("Вперемешку"), "", !(n > 1))}${b("keep", "alb-" + view.album.id, "chip tall ico", ic("plus") + L("Сохранить как плейлист"), "", !n)}</div></div></div>`
      + (x ? n ? `<ol class="pop" style="margin-top:14px">${x.tracks.map((t, i) => row1(t, "plplay", `${x.id}:${i}`, "", small.matches ? "" : `<span class="m s dur">${fmt(t.duration)}</span>`)).join("")}</ol>` : `<p class="empty">${L("Песни этого альбома сейчас недоступны.")}</p>` : view.album.error ? `<p class="empty">${esc(view.album.error)}</p>` : load3);
  },
  pl() {
    const p = list(view.p);
    if (!p) return PAGE.lib();
    if (plMore.id !== p.id) loadPl(p);
    const all = sorted(p), n = p.tracks.length, art = p.tracks.find(t => t.art), min = Math.round(p.tracks.reduce((x, t) => x + t.duration, 0) / 60), h = Math.floor(min / 60);
    const long = h ? `${h} ${L("ч")} ${min % 60} ${L("мин")}` : `${min} ${L("мин")}`;
    return b("go", "lib", "backb", ic("down", "left") + L("Медиатека")) + `<div class="plh">${glow(art?.art)}${mosaic(p.tracks)}<div><span class="s m">${L("Плейлист")}</span><h1>${esc(p.name)}${b("rename", p.id, "ib", ic("pen"), L("Переименовать"))}</h1><p class="m">${L("Песен:")} ${n}${n ? ", " + long : ""}${plMore.google ? ". " + L("Есть в YouTube Music") : ""}</p>
      <div class="chips">${b("plplay", all.id + ":0", "btn", ic("play", "f") + L("Слушать"), "", !n)}${b("shuffle", p.id, "chip tall ico", ic("mix") + L("Вперемешку"), "", n < 2)}${b("addto", p.id, "chip tall ico", ic("plus") + L("Добавить"))}${b("droppl", p.id, "chip tall ico", ic("bin"), L("Удалить плейлист"))}</div></div></div>`
      + (n ? `<div class="bar2"><label class="find">${ic("find")}<input data-t="plq" placeholder="${L("Найти в плейлисте")}" aria-label="${L("Найти в плейлисте")}" autocomplete="off">${b("clr", "plq", "ib clr", ic("wclose"), L("Очистить"))}</label>${b("sort", "", "chip tall", {own: L("Свой порядок"), name: L("По названию"), who: L("По артисту"), new: L("Сначала новые")}[view.sort] + ic("down"), L("Порядок песен"))}</div><ul data-t="plr"></ul>` : `<p class="empty">${L("Здесь пока нет песен. Нажми «Добавить» и выбери их в поиске.")}</p>`)
      + (n ? `<h2 class="hd2">${L("Подойдёт сюда")}${b("other6", "", "m s", L("Другие"))}</h2>` + (plMore.busy ? load3 : plMore.tracks.length ? `<ul>${plMore.tracks.map(t => `<li class="tr">${b("play", t.id, "", img(t) + two(t, `${t.artist}. ${L("Похожа на «")}${t.to}${L("»")}`))}${b("fit", t.id, "ib", ic("plus"), L("Добавить в плейлист"))}${dots(t)}</li>`).join("")}</ul>` : `<p class="empty">${L("Сейчас ничего не нашлось. Попробуй позже.")}</p>`) : "");
  },
  set() {
    const s = SEC[view.sec];
    if (s) return b("sec", "", "backb", ic("down", "left") + L("Настройки")) + `<div class="sech"><span class="ico" style="--c:${TINT[view.sec] || "#8a90b0"}">${ic(s[0])}</span><div><h1>${s[1]}</h1><p class="m s">${esc(s[2]())}</p></div></div><div class="box">${s[3]()}</div>`;
    return setHome();
  }
};
const pic = r => r.art ? `<img src="${esc(r.art)}" alt="" loading="lazy">` : `<span class="noart">${ic("lib")}</span>`;
const glow = art => art ? `<i class="glow" style="background-image:url('${esc(encodeURI(art))}')"></i>` : "";
const relKind = r => (r.single ? L("Сингл") : L("Альбом")) + (r.year ? `, ${r.year}` : "");
// Список песен, который играет как плейлист, но среди плейлистов не хранится
const record = (id, name, tracks, more) => made[id] = {...more, id, name, tracks};
const genList = tracks => record("gen-" + (view.list?.id || view.genre.replace(/[^\w-]+/g, "-")), view.list?.title || styleName(view.genre), tracks, {kind: "near"});
async function loadAlbum(id) {
  if (!made["alb-" + id]) { const a = await api("GET", "albums/" + encodeURIComponent(id)); record("alb-" + id, a.title, know(a.tracks), {...a, kind: "album"}); }
  return made["alb-" + id];
}
const adding = () => { const p = list(view.to); return p ? `<div class="ask"><div><b>${L("Добавляешь в «")}${esc(p.name)}${L("»")}</b><p class="m s">${L("Найди песню или открой жанр и нажимай плюс.")}</p></div>${b("pl", p.id, "btn", L("Готово"))}</div>` : ""; };
const results = () => adding() + found1();
const BESIDE = {pop: ["kpop", "soul", "decades"], rock: ["indie", "metal", "blues"], indie: ["rock", "folk", "pop"], metal: ["rock", "indie"], hiphop: ["soul", "reggae", "electronic"], soul: ["hiphop", "blues", "jazz"], electronic: ["pop", "hiphop", "ambient"],
  kpop: ["pop", "electronic"], jazz: ["blues", "soul", "classical"], blues: ["jazz", "rock", "soul"], classical: ["screen", "ambient", "jazz"], ambient: ["classical", "electronic"], folk: ["country", "indie"], country: ["folk", "blues"], reggae: ["latin", "african", "hiphop"],
  latin: ["reggae", "african"], african: ["reggae", "latin"], arabic: ["bollywood", "african"], bollywood: ["arabic", "pop"], screen: ["classical", "ambient"], decades: ["pop", "rock", "soul"]};
const baseOf = g => STYLE[g] ? g : g.replace("local:", "").toLowerCase().split(" ").pop().replace("-", ""); // «local:Polish rock»: rock
function beside(g) {
  const base = baseOf(g), local = shelfs.local.map(n => "local:" + n).filter(n => n !== g && baseOf(n) === base);
  return [...local, ...(g === base ? BESIDE[base] || [] : [base, ...(BESIDE[base] || [])])].filter(k => k.startsWith("local:") || STYLE[k]);
}
function genreHead() {
  const g = view.genre, l = view.list, n = found.busy ? 0 : found.tracks?.length || 0, heard = found.heard.length, name = l ? l.title : styleName(g), color = STYLE[baseOf(g)]?.[1] || "#4d8fd6";
  const back = l ? b("genre", g, "backb", ic("down", "left") + esc(styleName(g))) : b("genre", "", "backb", ic("down", "left") + L("Все жанры"));
  return back + `<div class="plh gh" style="--c:${color}">${l?.art ? `<img src="${esc(l.art)}" alt="">` : ring(g)}<div><h1>${esc(name)}</h1><p class="m">${n ? `${L("Песен:")} ${n}${heard ? `. ${L("Ты уже слушал:")} ${heard}` : ""}` : found.busy ? L("Ищу…") : ""}</p><div class="chips">${b("playgen", "", "btn", ic("play", "f") + L("Слушать"), "", !n)}${b("mixgen", "", "chip tall ico", ic("mix") + L("Вперемешку"), "", n < 2)}${heard ? b("newgen", "", "chip tall ico", ic("way") + L("Только новое для меня"), "", n <= heard) : ""}</div></div></div>`
    + (l ? "" : `<div class="chips near2"><span class="m s">${L("Рядом:")}</span>${beside(g).slice(0, 5).map(k => b("genre", k, "chip", esc(styleName(k)))).join("")}</div>`);
}
function found1() {
  if (!view.q && !view.genre) {
    const day = cfg.holidays && S.holiday;
    return `<h2>${L("Под дело и настроение")}</h2><div class="topics">${Object.keys(TOPIC).map(k => b("mix", k, "", swirl(k) + `<b>${TOPIC[k][0]}</b>`)).join("")}${["any", ...WORLDS].filter(k => k !== fest).map(k => b("fest", k, "", swirl("f-" + k) + `<b>${FIND[k][1]}</b>`)).join("")}${day && fest !== day ? b("fest", day, "", swirl("fest") + `<b>${L("Праздник")}</b>`) : ""}</div>`
      + `<h2>${L("Жанры")}</h2><div class="gen">${[...Object.keys(STYLE), ...shelfs.local.map(n => "local:" + n)].map(g => b("genre", g, "", ring(g) + `<span class="el">${esc(styleName(g))}</span>`)).join("")}</div>`;
  }
  const head = view.genre ? genreHead() : "";
  const shelf = !view.list && found.lists.length ? `<h2>${L("Плейлисты")}</h2><div class="shelf">${found.lists.map(p => b("ytlist", p.id, "cv", (p.art ? `<img src="${esc(p.art)}" alt="" loading="lazy">` : `<span class="noart">${ic("lib")}</span>`) + `<span><b class="el">${esc(p.title)}</b></span>`)).join("")}</div>` : "";
  if (found.busy) return head + (head ? load3 : `<p class="empty">${L("Ищу…")}</p>`);
  if (found.error) return head + `<p class="empty">${esc(found.error)}</p>`;
  if (head && found.tracks?.length) { // сначала песни, чтобы сразу было что включить
    const l = found.tracks, short = !view.list && !view.songs && l.length > 12;
    return head + `<section class="pop"><h2>${L("Песни")}</h2><ol>${(short ? l.slice(0, 10) : l).map(t => row1(t)).join("")}</ol>${short ? b("songs", "", "chip", L("Показать все")) : ""}</section>` + shelf;
  }
  return head + shelf + (found.tracks?.length ? `<ul>${found.tracks.map(t => row1(t)).join("")}</ul>` : `<p class="empty">${L("Ничего не нашлось. Попробуй другое название.")}</p>`);
}
// ---------- темы и жанры: картинки из art.js
const art = (k, c) => `<img class="${c}" src="${ART[k]}" alt="" draggable="false">`;
const swirl = k => art({"f-any": "m-any", "f-game": "c-game", "f-screen": "c-screen"}[k] || "m-" + k, "sw1");
const ring = g => art("g-" + (ART["g-" + baseOf(g)] ? baseOf(g) : "pop"), "ring");
function styleName(g) {
  if (STYLE[g]) return STYLE[g][0];
  const name = g.replace("local:", ""), words = name.toLowerCase().split(" "), kind = GENRE[words.pop().replace("-", "")], land = LAND[words.join(" ")];
  return land && kind ? `${land} ${kind.toLowerCase()}` : name;
}
// обложка из четырёх песен
const mosaic = tracks => { const four = [...new Map(tracks.filter(t => t.art).map(t => [t.art, t])).values()].slice(0, 4); return four.length < 4 ? img(tracks[0]) : `<span class="mos">${four.map(img).join("")}</span>`; };
// ---------- миксы и полки медиатеки
const shelfs = {mixes: Object.keys(ART).filter(k => k.startsWith("m-") && !["m-any", "m-fest"].includes(k)).map(k => k.slice(2)), artists: [], local: []}, mixing = {};
const loadLibrary = () => api("GET", "library").then(r => { Object.assign(shelfs, r); if (view.v === "lib" || view.v === "home") render(); }).catch(() => {});
let localAsked = false;
function loadStyles() {
  if (localAsked) return; localAsked = true;
  api("GET", "styles").then(r => { shelfs.local = r.local; if (view.v === "find") render(); }).catch(() => { localAsked = false; });
}
async function loadMix(k, again = false) {
  if (mixing[k] === "busy") return;
  mixing[k] = "busy"; render();
  try { const r = await api("POST", "mix/" + k, {again}); made["mix-" + k] = {id: "mix-" + k, name: TOPIC[k][0], day: new Date().toDateString(), tracks: know(r.tracks)}; mixing[k] = ""; }
  catch (e) { mixing[k] = e.message; }
  render(); if (view.v === "mix" && view.p === k) rise($$("main li"));
}

// ---------- страница плейлиста
let plMore = {id: null, albums: {}, google: false, tracks: [], busy: false};
function loadPl(p) {
  const mine = plMore = {id: p.id, albums: {}, google: false, tracks: [], busy: false}; view.plq = ""; view.sort = "own";
  api("GET", `playlists/${p.id}/about`).then(r => { Object.assign(mine, r); if (plMore === mine) render(); }).catch(() => {});
  if (p.tracks.length) fitting(mine);
}
function fitting(mine) {
  mine.busy = true;
  return api("GET", `playlists/${mine.id}/similar`).then(r => { mine.tracks = know(r.tracks); }).catch(() => { mine.tracks = []; }).then(() => { mine.busy = false; if (plMore === mine) render(); });
}
const SORT = {name: (x, y) => x.title.localeCompare(y.title), who: (x, y) => x.artist.localeCompare(y.artist)};
// В другом порядке плейлист и играет: такой список живёт отдельно и свой порядок не портит
function sorted(p) {
  if (view.sort === "own") return p;
  const id = `sort-${p.id}-${view.sort}`;
  return made[id] = {id, name: p.name, tracks: view.sort === "new" ? [...p.tracks].reverse() : [...p.tracks].sort(SORT[view.sort])};
}
function plRows() {
  const p = list(view.p), l = sorted(p), q = view.plq.trim().toLowerCase(), pc = !small.matches;
  const rows = l.tracks.map((t, n) => [t, n]).filter(([t]) => !q || `${t.title} ${t.artist} ${plMore.albums[t.id] || ""}`.toLowerCase().includes(q));
  return rows.map(([t, n]) => row1(t, "plplay", l.id + ":" + n, "", pc ? `<span class="m s el alb">${esc(plMore.albums[t.id] || "")}</span><span class="m s dur">${fmt(t.duration)}</span>` : "")).join("") || `<li class="empty">${L("Ничего не нашлось. Попробуй другое название.")}</li>`;
}
// ---------- карточка песни: сведения и действия без включения. На телефоне сначала короткое меню
let song = null;
function openSong(id) {
  const t = T.get(id), from = view.v === "pl" && has(list(view.p).tracks, id) ? view.p : null, mine = song = {t, from, brief: small.matches, facts: null, card: null, near: null};
  dlg().className = "song"; dlg().html = ""; songView(); if (!dlg().open) dlg().showModal(); dlg().scrollTop = 0;
  if (!mine.brief) songLoad(mine);
}
function songLoad(mine) {
  const path = `tracks/${encodeURIComponent(mine.t.id)}/`, put = k => v => { mine[k] = v; if (song === mine) songView(); };
  quiet(api("GET", path + "facts")).then(put("facts")); quiet(api("GET", path + "card")).then(put("card"));
  quiet(api("GET", path + "similar").then(r => { know(r.tracks); return r; })).then(put("near"));
}
function songView() {
  if (!song) return;
  const {t, from, brief, facts: f, card: c, near} = song, on = has(S.liked, t.id), no = has(S.banned, t.id), mine = S.playlists.filter(p => has(p.tracks, t.id));
  const line = (act, icon, text, v = t.id) => b(act, v, "ln", ic(...icon) + text);
  if (brief) return fill(dlg(), `<div class="np">${img(t)}${two(t)}${like(t)}</div>${line("one", ["play", "f"], L("Слушать"))}${line("later", ["after"], L("Включить следующей"))}${line("add", ["plus"], L("В плейлист"))}${line("share", ["send"], L("Поделиться"))}${line("aboutit", ["info"], L("О песне"))}${t.artist_id ? line("artist", ["man"], L("Артист"), t.artist_id) : ""}${from ? line("unput", ["bin"], L("Убрать из плейлиста")) : ""}${no ? line("unban", ["no"], L("Снова разрешить")) : line("banit", ["no"], L("Больше не включать"))}${t.artist_id ? isBarred(t.artist_id) ? line("unbar", ["no"], L("Снова включать артиста"), t.artist_id) : line("bar", ["man"], L("Не включать артиста"), t.artist_id) : ""}`);
  const facts = [[L("Жанр"), f?.genres?.join(", ") || GENRE[t.genre]], [L("Длина"), fmt(t.duration)], [L("Сколько раз слушал"), c && !c.error && String(c.plays)], [L("Впервые"), c?.first && new Date(c.first * 1000).toLocaleDateString(document.documentElement.lang, {day: "numeric", month: "long", year: "numeric"})]].filter(x => x[1]);
  const quick = (act, icon, text, cls = "") => b(act, t.id, "qk " + cls, ic(...icon) + `<span>${text}</span>`);
  fill(dlg(), `${b("close", "", "ib shut", ic("wclose"), L("Закрыть"))}<div class="top">${img(t)}<div><h2>${esc(t.title)}</h2>${t.artist_id ? b("artist", t.artist_id, "who1", esc(t.artist)) : esc(t.artist)}<p class="m s">${esc([f?.album, f?.year].filter(Boolean).join(", "))}</p></div></div>
    <div class="chips">${b("one", t.id, "btn", ic("play", "f") + L("Слушать"))}${b("share", t.id, "chip tall ico", ic("send") + L("Поделиться"))}${t.artist_id ? barB(t.artist_id) : ""}</div><div class="qks">${quick("later", ["after"], L("Следующей"))}${quick("like", ["heart", on ? "f" : ""], L("Любимое"), on ? "on" : "")}${quick("add", ["plus"], L("В плейлист"))}${no ? quick("unban", ["no"], L("Разрешить"), "on") : quick("banit", ["no"], L("Не включать"))}</div>
    <dl>${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    ${mine.length ? `<p class="m s">${L("Уже в плейлистах")}</p><div class="chips">${mine.map(p => b("pl", p.id, "chip", esc(p.name))).join("")}${from ? b("unput", t.id, "chip", L("Убрать из плейлиста")) : ""}</div>` : ""}
    <h2 class="hd2">${L("Похожие песни")}${near?.tracks?.length ? b("allnear", "", "m s", L("Включить все")) : ""}</h2>${!near ? load3 : near.tracks?.length ? `<ul>${near.tracks.slice(0, 6).map(x => `<li class="tr">${b("song", x.id, "", img(x) + two(x))}${b("one", x.id, "ib", ic("play", "f"), L("Слушать"))}</li>`).join("")}</ul>` : `<p class="empty">${esc(near.error || L("Сейчас ничего не нашлось. Попробуй позже."))}</p>`}<p class="s">${link(t)}</p>`);
}
// Закрыть карточку, не трогая другие окна
const shutSong = () => { if (song) { song = null; dlg().close(); } };

let searchTimer, searchNo = 0;
function search(wait) {
  clearTimeout(searchTimer); const no = ++searchNo, q = view.q.trim();
  found.busy = !!(q || view.genre); found.error = "";
  if (!found.busy) return;
  searchTimer = setTimeout(async () => {
    try { const r = await api("GET", "search?" + new URLSearchParams(view.list ? {list: view.list.id, style: view.genre} : view.genre ? {style: view.genre} : {q})); if (no !== searchNo) return; found.tracks = know(r.tracks); found.heard = r.heard; if (!view.list) found.lists = r.lists; }
    catch (e) { if (no !== searchNo) return; found.error = e.message; }
    found.busy = false; render(); rise($$("[data-t=res] li, [data-t=res] .cv"));
  }, wait);
}

// ---------- настройки: иконка, название, что сейчас выбрано, содержимое
const gap = '<i class="gap"></i>'; // разделяет карточки внутри раздела
const row = (n, sub, c) => `<div class="set"><span><b>${n}</b>${sub ? `<br><span class="m s">${sub}</span>` : ""}</span>${c}</div>`;
const col = (n, sub, c) => `<div class="set col"><b>${n}</b>${sub ? `<br><span class="m s">${sub}</span>` : ""}${c}</div>`;
const sw = (act, v, on, n) => `<button class="sw" role="switch" aria-checked="${on}" aria-label="${n}" data-a="${act}" data-v="${v}"></button>`;
const flip = (k, n, sub) => row(n, sub, sw("flip", k, cfg[k], n));
const seg = (k, opts, now = cfg[k]) => `<div class="chips">${opts.map(([v, n]) => tabB("cfg", k + ":" + JSON.stringify(v), now === v, n)).join("")}</div>`;
const keyName = c => ({Space: L("Пробел"), ArrowRight: "→", ArrowLeft: "←", ArrowUp: "↑", ArrowDown: "↓"}[c] || c.replace(/^Key|^Digit/, ""));
const label = (l, v) => l.find(x => x[0] === v)[1];
// ---------- вход в Google и сверка (offloop/google.py)
let G = null, gTimer, editKey = false;
// второе устройство: ПК показывает QR-код, телефон читает его камерой
let pair = "", pairTimer, eye = null;
function pairOff() { clearTimeout(pairTimer); pair = ""; }
function scanOff() { eye?.getTracks().forEach(t => t.stop()); eye = null; if ($("#scan").open) $("#scan").close(); }
async function scan(kind = "OFFLOOP1|") {
  const d = $("#scan");
  fill(d, `<h2>${L("Наведи камеру на QR-код")}</h2><video muted playsinline></video><p class="m s" role="status">${kind === "OFFLOOP1|" ? L("На ПК он в «Настройки» → «Google» → «Подключить телефон».") : L("На ПК он в «Настройки» → «Данные и сброс» → «Показать код».")}</p><div class="ft">${b("noscan", "", "chip tall", L("Отмена"))}</div>`);
  d.showModal();
  const video = $("video", d), end = Date.now() + 120000;
  try {
    if (!window.jsQR) await new Promise((ok, no) => { const s = document.createElement("script"); s.src = "/web/jsqr.js"; s.onload = ok; s.onerror = no; document.head.append(s); });
    const stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: "environment", width: {ideal: 1280}, height: {ideal: 720}}});
    if (!d.open) return stream.getTracks().forEach(t => t.stop());
    eye = stream; video.srcObject = stream; await video.play();
  } catch (e) { if (d.open) { scanOff(); toast(L("Камера недоступна. Разреши её для Offloop в настройках телефона")); } return; }
  const mine = eye, c = document.createElement("canvas"), g = c.getContext("2d", {willReadFrequently: true});
  while (eye === mine && d.open) {
    if (Date.now() > end) { scanOff(); return; }
    const w = video.videoWidth, h = video.videoHeight, k = Math.min(1, 800 / Math.max(w, h));
    if (w) {
      c.width = w * k; c.height = h * k; g.drawImage(video, 0, 0, c.width, c.height);
      const code = window.jsQR(g.getImageData(0, 0, c.width, c.height).data, c.width, c.height, {inversionAttempts: "dontInvert"});
      if (code?.data.startsWith(kind)) { scanOff(); return kind === "OFFLOOP1|" ? join(code.data) : exchange(code.data); }
      if (code?.data) $("[role=status]", d).textContent = L("Это другой QR-код. Нужен тот, что показывает Offloop на ПК.");
    }
    await new Promise(r => setTimeout(r, 120));
  }
}
async function exchange(text) {
  toast(L("Обмениваюсь с ПК…"));
  try { await gained(await api("POST", "swap/join", {text})); render(); } catch (e) { toast(e.message); }
}
async function join(text) {
  toast(L("Подключаю…"));
  try { await google("join", {text}); editKey = false; watchGoogle(); render(); toast(L("Готово, Google подключён")); } catch (e) { toast(e.message); }
}
async function reload(past = true) { // любимое и плейлисты изменились не здесь
  const {settings, history, ...rest} = await api("GET", "state"), was = ctx && list(ctx.p)?.tracks[ctx.n]?.id; Object.assign(S, rest, past ? {history} : {});
  const at = was ? list(ctx?.p)?.tracks.findIndex(t => t.id === was) ?? -1 : -1; if (at >= 0) ctx.n = at; // песни сдвинулись, место в очереди то же
  [S.liked, S.banned, S.history, ...S.playlists.map(p => p.tracks)].forEach(know);
}
async function google(what, body) {
  const r = what ? await api("POST", "google/" + what, body) : await api("GET", "google"), changed = G && r.rev !== G.rev;
  G = r;
  if (changed) await reload(false);
  render();
}
// Открыли приложение или медиатеку: сразу забрать то, что добавили на другом устройстве. На телефоне зовёт MainActivity
let caughtUp = 0;
function catchUp() {
  if (!G?.on || G.busy || Date.now() - Math.max(G.last * 1000, caughtUp) < 60000) return;
  caughtUp = Date.now();
  google("sync").catch(() => {}).finally(watchGoogle);
}
function watchGoogle() { // пока ждём кода или идёт сверка, спрашиваем часто
  clearTimeout(gTimer);
  gTimer = setTimeout(() => google().catch(() => {}).finally(watchGoogle), G?.code || G?.busy || Date.now() - caughtUp < 20000 ? 2000 : view.sec === "goog" ? 5000 : 60000);
}
const when = t => new Date(t * 1000).toLocaleString(document.documentElement.lang, {day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"});
const out = (href, text) => `<a href="${href}" target="_blank" rel="noreferrer">${text}</a>`;
function googleView() {
  if (!G) return load3;
  const err = G.error ? `<p class="note">${esc(L(G.error))}</p>` : "", intro = `<p class="m" style="margin:10px 0 4px">${L("Любимое и плейлисты станут одинаковыми в Offloop на ПК, на телефоне и в YouTube Music. Музыка играет и без входа.")}</p>`;
  const scanB = phone ? `<div class="note"><p>${L("Уже подключил Google на ПК? Просто отсканируй код с его экрана.")}</p>${b("scan", "", "btn", ic("scan") + L("Сканировать QR-код"))}</div>` : "";
  if (!G.client || editKey) return intro + err + scanB + `<ol class="steps">
    <li>${L("Открой")} ${out("https://console.cloud.google.com/projectcreate", "Google Cloud")} ${L("и создай проект. Это бесплатно, карта не нужна.")}</li>
    <li>${L("Включи в нём")} ${out("https://console.cloud.google.com/apis/library/youtube.googleapis.com", "YouTube Data API v3")}.</li>
    <li>${L("В разделе")} ${out("https://console.cloud.google.com/auth/overview", "Google Auth Platform")} ${L("впиши любое название и свою почту, тип: External. Потом в Audience нажми Publish app, иначе вход придётся повторять каждые 7 дней.")}</li>
    <li>${L("В")} ${out("https://console.cloud.google.com/auth/clients", "Clients")} ${L("создай ключ, тип: TVs and Limited Input devices.")}</li>
    <li>${L("Скопируй сюда оба значения. Телефон потом подключится по QR-коду.")}</li></ol>
    <form data-form="key"><input class="txt" name="id" placeholder="Client ID" aria-label="Client ID" autocomplete="off" spellcheck="false"><input class="txt" name="secret" type="password" placeholder="Client secret" aria-label="Client secret" autocomplete="off"><div class="chips"><button class="btn">${L("Сохранить ключ")}</button>${editKey ? b("gkey", "", "chip tall", L("Отмена")) : ""}</div></form>`;
  if (G.code) return intro + `<div class="code"><p>${L("Открой")} ${out(esc(G.url), esc(G.url.replace(/^https:\/\/(www\.)?/, "")))} ${L("на любом устройстве и введи код:")}</p><b>${esc(G.code)}</b><p class="m s">${L("Google предупредит, что приложение не проверено: это твой собственный ключ. Нажми «Дополнительно» и продолжи.")}</p>${load3}${b("goff", "", "chip", L("Отмена"))}</div>`;
  if (!G.on) return intro + err + scanB + `<div class="chips" style="margin-top:14px">${b("gon", "", "btn", L("Войти в Google"))}${b("gkey", "", "chip tall", L("Сменить ключ"))}</div>`;
  const a = G.asks;
  return row(esc(G.account || "Google"), G.busy ? L("Сверяю…") : G.last ? `${L("Сверено:")} ` + when(G.last) : "", b("gsync", "", "chip", L("Сверить сейчас"), "", G.busy)) + err
    + (a ? `<div class="note"><p>${a.here ? L("В YouTube исчезло много песен. Убрать их и здесь?") : L("Здесь исчезло много песен. Убрать их и в YouTube?")} ${a.name ? L("Плейлист «") + esc(a.name) + L("»") : L("Любимое")}: ${a.count}</p>${b("gforce", "", "chip", L("Да, убрать"))}</div>` : "")
    + (phone ? "" : pair ? `<div class="pair"><div class="qr">${pair}</div><div><b>${L("Подключи телефон")}</b><ol class="steps"><li>${L("Открой Offloop на телефоне.")}</li><li>${L("Зайди в «Настройки» → «Google».")}</li><li>${L("Нажми «Сканировать QR-код» и наведи камеру сюда.")}</li></ol><p class="m s">${L("Никому не показывай этот код: он даёт доступ к твоему YouTube. Через две минуты он спрячется.")}</p>${b("pair", "", "chip", L("Спрятать"))}</div></div>`
      : row(L("Телефон"), L("Подключится по QR-коду, вводить ничего не нужно"), b("pair", "", "chip", L("Подключить телефон"))))
    + row(L("Любимое"), L("Песни из «Понравившихся», обычные видео не попадают"), "")
    + `<h2>${L("Плейлисты")}</h2><p class="m s">${L("Сюда попадает только музыка. Обычные видео остаются в YouTube.")}</p>` + (G.lists.length ? G.lists.map(x => row(esc(x.title), x.gone ? L("Удалён в YouTube, здесь остался") : `${L("Песен:")} ${x.count}`, x.gone ? "" : sw("glist", x.remote, x.on, esc(x.title)))).join("") : `<p class="empty" style="padding-top:0">${L("Появятся после первой сверки.")}</p>`)
    + `<div class="chips" style="margin-top:18px">${b("goff", "", "chip", L("Отключить Google"))}</div>`;
}
let taste = null;
const loadTaste = () => api("GET", "taste").then(r => { taste = r; render(); }).catch(() => {});
// Первая страница настроек: карточка слушателя, частое под рукой и разделы
const TINT = {wow: "#f2557e", look: "#a77bf0", snd: "#1ee6d8", keys: "#6db8ff", goog: "#ffa04a", data: "#8fc75a"};
const SLEEP = ["0", "15", "30", "60"];
const QUICK = () => [
  ["look", L("Тема"), "theme", [["dark", L("Тёмная")], ["light", L("Светлая")], ["auto", L("Авто")]]],
  ["moon", L("Таймер сна"), "sleep", SLEEP.map(v => [v, v === "0" ? L("Нет") : v]), sleep === "0" ? L("Выключен") : `${L("Осталось:")} ${Math.ceil(left / 60)} ${L("мин")}`],
  ["dice", L("Эксперименты"), "power", POWER],
  ["vol", L("Одинаковая громкость"), "same"], ["eq", L("Эквалайзер"), "eqon"], ["way", L("Показывать следующую"), "open"]];
function quickTile([icon, name, k, opts, sub]) {
  const now = k === "sleep" ? sleep : cfg[k];
  if (small.matches) return b("cycle", k, "tl", ic(icon) + `<span><b class="el">${name}</b><span class="el m s">${opts ? sub || label(opts, now) : now ? L("Включено") : L("Выключено")}</span></span>`);
  if (!opts) return `<div class="tl">${ic(icon)}<b>${name}</b>${sw("flip", k, now, name)}</div>`;
  return `<div class="tl col">${`<div>${ic(icon)}<b>${name}</b>${k === "sleep" ? `<span class="m s">${sleep === "0" ? L("в минутах") : sub}</span>` : ""}</div>`}${k === "sleep" ? `<div class="chips">${opts.map(([v, n]) => tabB("sleep", v, now === v, n)).join("")}</div>` : seg(k, opts)}</div>`;
}
function setHome() {
  const x = taste, good = x?.genres.filter(g => g[1] > 0.1).slice(0, 2).map(g => GENRE[g[0]]) || [];
  const me = `<section class="me mini2">${b("sec", "wow", "top", `<span class="q">${ic(x ? KIND[x.kind][0] : "man")}</span><span><span class="m s">${L("Алгоритм считает, что ты")}</span><b class="big1 el">${x ? KIND[x.kind][1] : "…"}</b><span class="m s el">${x ? [good.join(", "), `${L("Песен услышано")}: ${x.heard}`].filter(Boolean).join(". ") : ""}</span></span><span class="chip">${L("Подробнее")}</span>`, L("Твоя карточка слушателя"))}</section>`;
  return `<h1>${L("Настройки")}</h1>${me}<h2>${L("Под рукой")}</h2><div class="tls">${QUICK().map(quickTile).join("")}</div><h2>${L("Все настройки")}</h2><div class="tls secs">${Object.entries(SEC).filter(([k]) => TINT[k] && (k !== "keys" || !small.matches)).map(([k, x]) => b("sec", k, "tl", `<span class="ico" style="--c:${TINT[k]}">${ic(x[0])}</span><span><b class="el">${x[1]}</b><span class="el m s">${esc(x[2]())}</span></span>`)).join("")}</div>`
    + `<div class="foot"><span class="m s">${esc(SEC.about[2]())}</span>${b("sec", "about", "chip tall ico", ic("info") + L("О программе"))}${kofi("btn", L("Поддержать"))}</div>`;
}
function tasteView() { // карточка слушателя: каким его видит алгоритм
  if (!taste) return `<div class="me">${load3}</div>`;
  const x = taste, [icon, name, about] = KIND[x.kind], good = x.genres.filter(g => g[1] > 0.1).slice(0, 5), bad = x.genres.filter(g => g[1] < -0.35);
  const line = (n, l) => l.length ? `<p class="s"><span class="m">${n}:</span> ${esc(l.join(", "))}</p>` : "";
  const facts = [[L("Песен услышано"), x.heard], [L("Понравилось"), x.rated ? x.finished + " %" : 0], [L("Удачных экспериментов"), x.tries[1] ? `${x.tries[0]} ${L("из")} ${x.tries[1]}` : 0], [L("Любимые годы"), x.decade && x.decade + "–" + (x.decade + 9)]].filter(f => f[1]);
  return `<section class="me" aria-label="${L("Твоя карточка слушателя")}"><div class="top"><div class="q">${ic(icon)}</div><div><span class="m s">${L("Алгоритм считает, что ты")}</span><h2>${name}</h2><p class="m">${about}</p></div></div>`
    + (x.kind === "new" ? `<div class="learn" role="img" aria-label="${x.rated} / ${x.need}"><i style="width:${x.rated / x.need * 100}%"></i></div><p class="m s">${L("Реакций до первого вывода:")} ${x.need - x.rated}</p>` : "")
    + (good.length ? `<ul class="bars">${good.map(([g, v]) => `<li><span>${GENRE[g]}</span><span class="rail2"><i style="width:${Math.round(v * 100)}%"></i></span></li>`).join("")}</ul>` : "")
    + (facts.length ? `<dl>${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>` : "")
    + line(L("Любимые артисты"), x.artists.slice(0, 6)) + line(L("Скорее не твоё"), bad.map(g => GENRE[g[0]]))
    + `<p class="m s">${x.kind === "new" ? L("Пока включает только похожее, без экспериментов.") : `${L("Другой жанр сейчас примерно в одной песне из")} ${Math.round(1 / x.share)}. ${L("Offloop меняет это сам: удачные эксперименты учащаются, неудачные редеют.")}`}</p></section>`;
}

// Подписи зависят от языка, поэтому собираются заново, когда его меняют
let FEST, FIND, KIND, GENRE, STYLE, TOPIC, LAND, WHY, EQS, POWER, THEME, HOTS, BLOCK, DO, NAV, SEC, lang = null;
function words() {
  lang = cfg.lang; setLang(lang);
  GENRE = {electronic: L("Электроника"), hiphop: L("Хип-хоп"), rock: L("Рок"), pop: L("Поп"), soul: L("Соул и фанк"), jazz: L("Джаз и блюз"), folk: L("Фолк"), ambient: L("Эмбиент"), classical: L("Классика"), world: L("Музыка мира")};
  TOPIC = {study: [L("Учёба"), L("Чтобы сосредоточиться")], road: [L("Дорога"), L("Для машины и поездок")], sport: [L("Спорт"), L("Для тренировки")], sleep: [L("Сон"), L("Тихо, чтобы уснуть")],
    party: [L("Вечеринка"), L("Чтобы танцевать")], rest: [L("Отдых"), L("Спокойно и без спешки")], love: [L("Романтика"), L("Для двоих")], sad: [L("Грусть"), L("Когда хочется погрустить")],
    good: [L("Хорошее настроение"), L("Чтобы улыбнуться")], energy: [L("Заряд энергии"), L("Чтобы проснуться")], game: [L("Игры"), L("Фон для игры")]};
  STYLE = {pop: [GENRE.pop, "#f2557e"], rock: [GENRE.rock, "#d8553a"], indie: [L("Инди"), "#c79a3a"], metal: [L("Метал"), "#8a90a8"], hiphop: [GENRE.hiphop, "#d9a02a"], soul: [L("R&B и соул"), "#c8662e"],
    electronic: [GENRE.electronic, "#a13bd6"], kpop: ["K-Pop", "#e069b0"], jazz: [L("Джаз"), "#4d8fd6"], blues: [L("Блюз"), "#4a6ed0"], classical: [GENRE.classical, "#9a8fc0"], ambient: [GENRE.ambient, "#39b59a"],
    folk: [GENRE.folk, "#6aa53a"], country: [L("Кантри"), "#b98a4a"], reggae: [L("Регги"), "#4fae5a"], latin: [L("Латино"), "#ff8a4a"], african: [L("Африка"), "#d9742a"], arabic: [L("Арабская"), "#2aa8a0"],
    bollywood: [L("Болливуд"), "#e0559a"], screen: [L("Саундтреки"), "#1ec6bc"], decades: [L("По годам"), "#c04fe0"]};
  LAND = {russian: L("Российский"), polish: L("Польский"), german: L("Немецкий"), french: L("Французский"), italian: L("Итальянский"), spanish: L("Испанский"), turkish: L("Турецкий")};
  WHY = {near: L("похожая"), try: L("эксперимент"), holiday: L("праздничная"), rare: L("малоизвестная"), new: L("новинка"), game: L("из игр"), screen: L("из кино")};
  FIND = {any: ["way", L("Открытия"), L("Играют малоизвестные артисты и новинки вперемешку")], rare: ["gem", L("Малоизвестное")], new: ["star", L("Новинка")],
    game: ["pad", L("Музыка из игр"), L("Саундтреки и темы, от старых приставок до новинок"), L("Из игр")], screen: ["film", L("Музыка из кино"), L("Песни и темы из фильмов и сериалов"), L("Из кино")]}; // any включает кнопка, rare и new подписывают песни
  KIND = { // виды слушателя считает core.listener
    new: ["find", L("загадка"), L("Послушай ещё немного, и здесь появится твой портрет.")],
    explorer: ["dice", L("исследователь"), L("Чужие жанры тебя не пугают: эксперименты часто удаются.")],
    picky: ["no", L("ценитель"), L("Ты точно знаешь, чего хочешь, и лишнее пропускаешь без жалости.")],
    loyal: ["heart", L("однолюб"), L("Есть жанр, к которому ты всегда возвращаешься.")],
    wide: ["lib", L("всеядный меломан"), L("Тебе нравится самая разная музыка.")],
    easy: ["play", L("лёгкий на подъём слушатель"), L("Тебе легко угодить, а любимый жанр ещё не определился.")]};
  FEST = { // значок, название, пояснение
    newyear: ["tree", L("Новый год"), L("Зимние и праздничные песни подряд")],
    love: ["love", L("О любви"), L("Песни о любви ко Дню святого Валентина")],
    spooky: ["pumpkin", L("Хэллоуин"), L("Песни для Хэллоуина, от страшных до смешных")]};
  EQS = [["flat", L("Ровно")], ["bass", L("Больше баса")], ["voice", L("Голос")], ["soft", L("Мягко")], ["rock", L("Рок")], ["pop", L("Поп")], ["dance", L("Танцы")], ["classic", L("Классика")], ["own", L("Своё")]];
  POWER = [["auto", L("Сам")], ["min", L("Редко")], ["mid", L("Иногда")], ["max", L("Часто")]];
  THEME = [["dark", L("Тёмная")], ["light", L("Светлая")], ["auto", L("Как в системе")]];
  HOTS = [["logo", L("Фирменный")], ["#ffb84d", L("Янтарный")], ["#5fd6a8", L("Мятный")], ["#6db8ff", L("Голубой")], ["#ff8fb1", L("Розовый")], ["#b79cff", L("Сиреневый")]];
  BLOCK = {week: L("Подборка недели"), wow: L("Удиви меня"), cont: L("Продолжить"), mixes: L("Миксы на сегодня"), who: L("Часто слушаешь"), recent: L("Недавно играло"), fresh: L("Новое для тебя"), pls: L("Твои плейлисты")};
  DO = {toggle: L("Играть или пауза"), next: L("Следующая"), prev: L("Предыдущая"), wow: L("Удиви меня"), like: L("В любимое"), ban: L("Больше не включать")};
  NAV = [["home", L("Главная")], ["find", L("Поиск")], ["lib", L("Медиатека")], ["set", L("Настройки")]];
  SEC = {
  wow: ["dice", L("Сюрпризы"), () => `${L("Эксперименты:")} ${cfg.power === "auto" ? L("сам решает") : label(POWER, cfg.power).toLowerCase()}, ${cfg.rest ? `${L("повтор не раньше")} ${cfg.rest} ${L("дн.")}` : L("только новые песни")}`, () =>
    tasteView()
    + col(L("Как часто экспериментировать"), L("Обычно Offloop включает похожее на то, что тебе нравится, и лишь иногда пробует другой жанр. «Сам»: частоту подберёт по твоим реакциям. Первые песни всегда без экспериментов"), seg("power", POWER))
    + flip("holidays", L("Праздничные сюрпризы"), L("Кружок на главной под Новый год, День влюблённых и Хэллоуин"))
    + flip("noai", L("Не включать музыку ИИ"), L("По открытым спискам loved.music и Soul Over AI. Артисты, которых ты любишь, останутся"))
    + flip("open", L("Сразу показывать следующую"), L("Если сюрпризы не нужны"))
    + col(L("Повторять песни, которые уже играли"), L("Касается только сюрпризов. Сам ты можешь включить любую песню"), seg("rest", [[0, L("Никогда")], [1, L("Через день")], [3, L("3 дня")], [7, L("7 дней")], [30, L("30 дней")]]))
    + col(L("Когда плейлист закончился"), "", seg("after", [["wow", L("Удивлять")], ["loop", L("Начать сначала")], ["stop", L("Остановиться")]]))
    + gap + col(L("Жанры для сюрпризов"), L("Выключенные не попадут в сюрпризы и новое"), `<div class="chips">${S.genres.map(g => tabB("gen", g, !cfg.off.includes(g), GENRE[g])).join("")}</div>`)],
  look: ["look", L("Вид"), () => `${label(THEME, cfg.theme)} ${L("тема,")} ${label(HOTS, cfg.hot).toLowerCase()} ${L("цвет")}`, () =>
    col(L("Язык"), "", seg("lang", [["auto", L("Как в системе")], ["ru", "Русский"], ["en", "English"]]))
    + col(L("Тема"), "", seg("theme", THEME))
    + col(L("Цвет кнопок"), "", `<div class="dots">${HOTS.map(([c, n]) => `<button class="dot" style="--d:${c === "logo" ? "conic-gradient(from 200deg,#a13bd6,#1ee6d8,#a13bd6,#f2557e,#ffa04a,#f2557e,#a13bd6)" : c}" data-a="cfg" data-v="${esc("hot:" + JSON.stringify(c))}" aria-pressed="${cfg.hot === c}" aria-label="${n}" title="${n}"></button>`).join("")}</div>`)
    + col(L("Размер текста"), "", seg("size", [["small", L("Меньше")], ["mid", L("Обычный")], ["big", L("Больше")]]))
    + flip("motion", L("Анимации"), L("Плавное появление и движение"))
    + gap + (small.matches ? "" : flip("right", L("Колонка «Дальше» справа"), L("Песня и сюрприз всегда на виду")))
    + (win.own ? col(L("Прятать в трей"), L("Музыка играет дальше, значок остаётся возле часов"), seg("tray", [["close", L("Крестиком")], ["min", L("Кнопкой «Свернуть»")], ["off", L("Никогда")]])) : "")
    + col(L("С чего начинать"), L("Экран при запуске"), seg("first", [["home", L("Главная")], ["find", L("Поиск")], ["lib", L("Медиатека")]]))
    + `<h2>${L("Блоки на главной")}</h2>` + cfg.home.map(([k, on], i) => row(BLOCK[k], "", `<span class="ord">${b("move", i + ":-1", "ib", ic("down", "up"), `${L("Выше:")} ` + BLOCK[k], !i)}${b("move", i + ":1", "ib", ic("down"), `${L("Ниже:")} ` + BLOCK[k], i === cfg.home.length - 1)}${sw("block", k, on, BLOCK[k])}</span>`)).join("")],
  snd: ["vol", L("Звук"), () => sleep !== "0" ? `${L("Таймер сна:")} ${Math.ceil(left / 60)} ${L("мин")}` : cfg.fade ? `${L("Плавный переход")} ${cfg.fade} ${L("с")}` : L("Без плавного перехода"), () =>
    col(L("Плавный переход между песнями"), '<span data-t="fadeL"></span>', `<input type="range" data-t="fade" min="0" max="12" aria-label="${L("Плавный переход, секунды")}">`)
    + flip("same", L("Одинаковая громкость песен"), L("Тихие песни станут громче, громкие тише. Главная громкость твоя"))
    + flip("level", L("Сглаживать громкость внутри песни"), L("Громкие места тише, тихие слышнее"))
    + gap + row(L("Эквалайзер и фильтры"), cfg.eqon ? "" : L("Выключены, звук без изменений"), sw("flip", "eqon", cfg.eqon, L("Эквалайзер и фильтры")))
    + (cfg.eqon ? `<div class="set col">${seg("eq", EQS)}<svg class="curve" viewBox="0 0 300 80" preserveAspectRatio="none" aria-hidden="true"><path class="zero" d="M0 40H300"/><path data-t="curve" d=""/></svg>${BANDS()}</div>`
      + col(L("Убрать низкий гул"), L("Срезает всё ниже выбранной частоты"), seg("lowcut", [[0, L("Нет")], [40, L("40 Гц")], [80, L("80 Гц")], [120, L("120 Гц")], [200, L("200 Гц")]]))
      + col(L("Убрать шипение"), L("Срезает всё выше выбранной частоты"), seg("highcut", [[0, L("Нет")], [16000, L("16 кГц")], [12000, L("12 кГц")], [8000, L("8 кГц")], [5000, L("5 кГц")]]))
      + col(L("Ширина стерео"), '<span data-t="widthL"></span>', `<input type="range" data-t="width" min="0" max="200" step="5" aria-label="${L("Ширина стерео, проценты")}">`) : "")
    + gap + col(L("Таймер сна"), L("Идёт, пока играет музыка"), `<div class="chips">${[["0", L("Выключен")], ["15", L("15 минут")], ["30", L("30 минут")], ["60", L("1 час")]].map(([v, n]) => tabB("sleep", v, sleep === v, n)).join("")}</div>`)],
  keys: ["kbd", L("Клавиши"), () => `${L("Удиви меня:")} ${keyName(cfg.keys.wow)}${L(", пауза:")} ${keyName(cfg.keys.toggle)}`, () => `<p class="m" style="margin:10px 0">${L("Нажми на клавишу справа, затем новую на клавиатуре.")}</p>` + Object.keys(DO).map(k => row(DO[k], "", b("rec", k, "chip key " + (rec === k ? "rec" : ""), rec === k ? L("Нажми…") : esc(keyName(cfg.keys[k])), DO[k] + L(": изменить клавишу")))).join("")],
  goog: ["sync", "Google", () => G?.on ? L(G.error) || L("Любимое и плейлисты как в YouTube Music") : L("Общие плейлисты и любимое на всех устройствах"), googleView],
  data: ["box", L("Данные и сброс"), () => S.banned.length ? `${L("Не включаем песен:")} ${S.banned.length}` : L("Всё хранится на этом устройстве"), () =>
    swapView()
    + row(L("Сохранить копию"), L("История, вкус, любимое, плейлисты и настройки одним файлом. Вход в Google в неё не попадает"), b("copy", "", "chip", L("Сохранить")))
    + row(L("Загрузить из файла"), L("Копия добавится к тому, что уже есть, ничего не удалив. Файл настроек тоже подойдёт"), b("open", "", "chip", L("Выбрать файл")))
    + row(L("Сохранить только настройки"), "", b("save", "", "chip", L("Сохранить")))
    + gap + row(L("Очистить историю"), L("Offloop забудет, что играло и чему научился"), b("wipe", "", "chip", L("Очистить")))
    + row(L("Вернуть обычные настройки"), L("Музыка и плейлисты останутся"), b("reset", "", "chip", L("Вернуть")))
    + `<h2>${L("Больше не включать")}</h2>` + (S.banned.length ? `<ul>${S.banned.map(t => `<li class="set">${two(t)}${b("unban", t.id, "chip", L("Вернуть"))}</li>`).join("")}</ul>` : `<p class="empty" style="padding-top:0">${L("Пусто. Сюда попадают песни после кнопки «Больше не включать».")}</p>`)
    + (S.barred.length ? `<h2>${L("Артисты, которых не включаю")}</h2><ul>${S.barred.map(x => `<li class="set">${b("artist", x.id, "el", esc(x.name || "?"))}${b("unbar", x.id, "chip", L("Вернуть"))}</li>`).join("")}</ul>` : "")],
  about: ["info", L("О программе"), () => U.version ? `${L("Вышла новая версия:")} ${U.version}` : "Offloop " + S.version, () =>
    `<div class="aboutme">${LOGO}<div><b>Offloop</b><p class="m s">${L("Музыка, которой ты ещё не слышал")}</p></div></div>` + (U.on ? row(`Offloop ${S.version}`, U.version ? `${L("Вышла новая версия:")} ${esc(U.version)}. ${upText()}` : U.error ? esc(L(U.error)) : L("Обновления приходят с GitHub"), U.version ? upB() : b("upcheck", "", "chip", L("Проверить"))) + flip("updates", L("Обновлять автоматически"), phone ? L("Offloop сам найдёт новую версию и предложит поставить") : L("Новая версия скачается сама и встанет, когда выйдешь из Offloop")) : "")
    + gap + row(L("Музыка"), L("YouTube Music. Альбом и год: Deezer. Тексты: LRCLIB. Права принадлежат авторам и артистам. Offloop не связан с этими сервисами."), "")
    + row(L("Списки ИИ-артистов"), `<a href="https://loved.music" target="_blank" rel="noreferrer">loved.music</a>, <a href="https://souloverai.com" target="_blank" rel="noreferrer">Soul Over AI</a>. ${L("Лицензия CC BY 4.0")}`, "")
    + row(L("Данные"), L("Настройки и история хранятся только на этом устройстве. Рекламы и слежки нет. YouTube, Deezer и LRCLIB видят запросы песен и твой IP-адрес, но не твоё имя. У GitHub Offloop спрашивает новую версию и список ИИ-артистов, у PyPI новую библиотеку звука, а сервис из твоей ссылки видит, какой плейлист ты переносишь. Если войти в Google, туда попадут только твои плейлисты и любимое."), "")
    + row(L("Лицензия"), L("Свободная программа, GPL-3.0. Поставляется без гарантий."), `<a class="chip lnk" href="https://github.com/DezFix/Offloop" target="_blank" rel="noreferrer">GitHub</a>`)
    + gap + row(L("Приветствие"), L("Язык, жанры и сюрпризы за три шага"), b("hi", "0", "chip", L("Открыть")))
    + row(L("Поддержать"), L("Offloop бесплатный. Если он нашёл тебе хорошую песню, можно угостить автора кофе"), kofi("chip lnk", "Ko-fi"))]
};
  about = {id: "", facts: null, artist: null, lyrics: null};
  $("#app").dataset.kind = "";
}

// ---------- приветствие: один раз при первом запуске
const HI = [
  () => `<h1>${L("Привет! Это Offloop")}</h1><p class="m">${L("Он сам находит музыку, которую ты ещё не слышал. Настроим за три шага.")}</p>${col(L("Язык"), "", seg("lang", [["auto", L("Как в системе")], ["ru", "Русский"], ["en", "English"]]))}${col(L("Тема"), "", seg("theme", THEME))}`,
  () => `<h1>${L("Что тебе обычно нравится?")}</h1><p class="m">${L("Выбери несколько жанров. Остальное Offloop поймёт сам, пока ты слушаешь.")}</p><div class="chips tallc">${S.genres.map(g => tabB("love", g, cfg.love.includes(g), GENRE[g])).join("")}</div>`,
  () => `<h1>${L("Как часто экспериментировать?")}</h1><p class="m">${L("Обычно играет похожее на то, что тебе нравится. Иногда Offloop пробует другой жанр. «Сам»: частоту подберёт по твоим реакциям.")}</p><div class="chips tallc">${POWER.map(([v, n]) => tabB("cfg", "power:" + JSON.stringify(v), cfg.power === v, n)).join("")}</div><p class="m s">${L("Всё это можно поменять в настройках.")}</p>`
];
function hiView() {
  const d = $("#hi"), n = view.step, was = d.step ?? -1;
  if (n < 0) { if (d.open) d.close(); d.step = -1; return; }
  if (!d.firstChild) d.innerHTML = '<div class="dice"></div><div class="stage"></div><div class="ft"></div>';
  fill($(".dice", d), LOGO);
  fill($(".stage", d), HI[n]());
  fill($(".ft", d), `<span class="steps3" role="img" aria-label="${L("Шаг")} ${n + 1} / 3">${HI.map((_, i) => `<i class="${i === n ? "on" : ""}"></i>`).join("")}</span>${n ? b("hi", n - 1, "chip tall", L("Назад")) : b("hi", -1, "chip tall", L("Пропустить"))}${b("hi", n < 2 ? n + 1 : -1, "btn", n < 2 ? L("Продолжить") : L("Готово"))}`);
  if (!d.open) { d.showModal(); $(".btn", d).focus(); }
  if (was !== n) {
    d.step = n; $(".stage", d).scrollTop = 0;
    move($(".dice .mark", d), [{transform: "rotate(-140deg) scale(.7)"}, {transform: "none"}], 620);
    [...$(".stage", d).children].forEach((e, i) => move(e, [{opacity: 0, transform: `translateX(${n < was ? -28 : 28}px)`}, {opacity: 1, transform: "none"}], 380, i * 60));
  }
}

// ---------- быстрый эквалайзер: на ПК над громкостью, на телефоне снизу
const eqB = () => b("eqp", "", "ib " + (cfg.eqon && (cfg.eq !== "flat" || cfg.lowcut || cfg.highcut) ? "on" : ""), ic("eq"), L("Эквалайзер"));
const BANDS = () => `<div class="eqs">${FREQ.map((f, i) => `<label class="band"><span data-t="bandL" data-n="${i}"></span><span class="rail"><input type="range" data-t="band" data-n="${i}" min="-12" max="12" aria-label="${f < 1000 ? f + ` ${L("Гц")}` : f / 1000 + ` ${L("кГц")}`}"></span><span class="m">${f < 1000 ? f : f / 1000 + "k"}</span></label>`).join("")}</div>`;
const EQP = () => `<div class="scrim" data-a="eqp" hidden></div><section class="eqp" role="dialog" aria-label="${L("Эквалайзер")}" tabindex="-1" hidden><div class="eh"></div><div class="eb"><canvas aria-hidden="true"></canvas><div class="ebands"></div><div class="ec"></div></div><div class="lk">${b("eqmore", "", "", L("Все настройки звука"))}</div></section>`;
function eqView() {
  const p = $(".eqp"), on = view.eq, phoneLike = small.matches;
  if (on) {
    fill($(".eh", p), `<b class="big1">${L("Эквалайзер")}</b>${sw("flip", "eqon", cfg.eqon, L("Эквалайзер и фильтры"))}${b("eqp", "", "ib", ic("down"), L("Закрыть эквалайзер"))}`);
    fill($(".ebands", p), BANDS()); fill($(".ec", p), seg("eq", EQS));
    $(".eb", p).classList.toggle("off", !cfg.eqon); $(".eb", p).inert = !cfg.eqon;
  }
  if (!!p.on === on) return;
  p.on = on; $(".scrim").hidden = !on;
  const away = phoneLike ? {transform: "translateY(100%)"} : {opacity: 0, transform: "translateY(18px) scale(.94)"}, here = {opacity: 1, transform: "none"};
  if (on) {
    p.hidden = false; p.style.bottom = "";
    if (view.full && !phoneLike) { // в большом плеере встаёт над кнопками, чтобы их не закрывать
      const box = $("#app").getBoundingClientRect(); p.style.bottom = Math.max(8, Math.min(box.bottom - $(".full .ctl").getBoundingClientRect().top + 6, box.height - p.offsetHeight - 8)) + "px";
    }
    p.focus({preventScroll: true});
    move(p, [away, here], 320); move($(".scrim"), [{opacity: 0}, {opacity: 1}], 260);
    $$(".band .rail", p).forEach((e, i) => move(e, [{opacity: 0, transform: "scaleY(.1)"}, {opacity: 1, transform: "none"}], 420, 60 + i * 28));
    if (!dancing && !calm()) { dancing = true; requestAnimationFrame(dance); }
  } else {
    if (p.contains(document.activeElement)) $$("[data-a=eqp].ib").find(e => !p.contains(e) && e.offsetParent)?.focus({preventScroll: true});
    after(move(p, [here, away], 200, 0, "both"), () => { p.hidden = !p.on; });
  }
}

// ---------- отрисовка: меняем только те части, где что-то изменилось
const small = matchMedia("(max-width:760px)"), light = matchMedia("(prefers-color-scheme:light)");
const onNav = k => view.v === k || (k === "home" && view.v === "week") || (k === "lib" && view.v === "pl") || (view.v === "mix" && k === view.mixFrom) ? "on" : "";
// Стрелка «Наверх» появляется, когда ушли от начала дальше, чем на экран
function upView() {
  const m = $("main"), x = $(".totop"), r = m.getBoundingClientRect();
  x.hidden = m.scrollTop < m.clientHeight;
  x.style.left = r.left + r.width / 2 + "px"; x.style.top = r.bottom - 58 + "px";
}
document.addEventListener("scroll", e => { if (e.target.tagName === "MAIN") upView(); }, true);
addEventListener("resize", () => { if ($(".totop")) upView(); });
function fill(e, html) {
  if (!e || e.html === html) return false;
  const f = document.activeElement, inside = e.contains(f) && f.dataset.a !== undefined ? `[data-a="${CSS.escape(f.dataset.a)}"][data-v="${CSS.escape(f.dataset.v)}"]` : null;
  e.innerHTML = e.html = html;
  if (inside) $(inside, e)?.focus({preventScroll: true});
  return true;
}
let pageKey = "", shown = "";
const UP = () => b("totop", "", "totop", ic("down", "turn"), L("Наверх"));
const FULL = () => `<div class="full" role="dialog" aria-label="${L("Песня")}" hidden><div class="bg"></div><div class="hd"></div><div class="two"><section class="lft"><div class="art"></div><div class="tt"></div><div class="con"></div><div class="one"></div></section><section class="rgt"><div class="tabc"></div><div class="panel"></div></section></div></div>`;
function render() {
  if (!S) return;
  if (lang !== cfg.lang) words();
  const app = $("#app"), kind = small.matches ? "phone" : "pc", d = document.documentElement;
  d.dataset.theme = cfg.theme === "auto" ? (light.matches ? "light" : "dark") : cfg.theme; d.dataset.hot = cfg.hot; if (cfg.hot === "logo") d.style.removeProperty("--hot"); else d.style.setProperty("--hot", cfg.hot);
  if (app.dataset.kind !== kind) {
    app.dataset.kind = kind; pageKey = "";
    app.innerHTML = kind === "pc" ? `<div class="body"><nav class="side" aria-label="${L("Разделы")}"></nav><main class="scroll"></main><aside class="right" aria-label="${L("Сейчас играет")}"><div class="rart"></div><div class="nm"></div><h3>${L("Дальше")}</h3><div class="nx"></div></aside></div>` + UP() + FULL() + '<footer class="dock"><div class="np"></div><div class="mid"></div><div class="vol"></div></footer>' : `<main class="scroll"></main><div class="mini"></div><nav class="tabs" aria-label="${L("Разделы")}"></nav>` + UP() + FULL();
    app.insertAdjacentHTML("beforeend", EQP());
  }
  app.className = `${kind} ${cfg.size} ${cfg.right ? "" : "noright"} ${playing ? "playing" : "paused"} ${calm() ? "calm" : ""}`;
  if (view.v === "pl" && !list(view.p)) view.v = "lib";
  const main = $("main"), key = [view.v, view.tab, view.p, view.sec, view.v === "artist" ? view.artist?.id : "", view.v === "album" ? view.album.id : ""].join(), top = key === pageKey ? main.scrollTop : 0;
  const redrawn = fill(main, PAGE[view.v]()) || key !== pageKey;
  if (key !== pageKey) rise(main.children);
  pageKey = key;
  if (view.v === "pl" && $("[data-t=plr]")) { const q = $("[data-t=plq]"); if (q.value !== view.plq && document.activeElement !== q) q.value = view.plq; fill($("[data-t=plr]"), plRows()); }
  songView();
  if (view.v === "find") { const q = $("[data-t=q]"); if (q.value !== view.q && document.activeElement !== q) q.value = view.q; fill($("[data-t=res]"), results()); }
  if (redrawn) main.scrollTop = top; // только когда списки уже на месте: пустую страницу прокручивать некуда
  upView();
  const t = cur?.track, name = t ? `<b class="el big1">${esc(t.title)}</b><span class="el m">${esc(t.artist)}</span>` : `<b class="el big1">${L("Ничего не играет")}</b><span class="m">${L("Нажми «Удиви меня»")}</span>`;
  const art = t ? b("full", "", "open", img(t), L("Открыть песню")) : `<span class="noart huge">${LOGO}</span>`;
  const full = $(".full"), open = !!(view.full && t), from = $(kind === "pc" && cfg.right ? ".rart img" : ".np img")?.getBoundingClientRect();
  if (!view.card && kind === "phone") view.card = "next"; // текст на телефоне виден строкой под кнопками
  if (kind === "pc") {
    fill($(".side"), `<div class="logo">${LOGO}Offloop</div>${NAV.map(n => b("go", n[0], "nav " + onNav(n[0]), ic(n[0]) + n[1])).join("")}${S.playlists.length ? `<h3>${L("Плейлисты")}</h3>` : ""}${S.playlists.map(p => b("pl", p.id, "pl", img(p.tracks[0]) + `<span class="el">${esc(p.name)}</span>`)).join("")}`);
    if (fill($(".rart"), art)) swap($(".rart img"));
    fill($(".nm"), t ? `<div class="row"><div><b class="el big1">${esc(t.title)}</b>${t.artist_id ? b("artist", t.artist_id, "el m who3", esc(t.artist)) : `<span class="el m">${esc(t.artist)}</span>`}</div>${like(t)}${dots(t)}</div>${link(t)}` : name); fill($(".nx"), nextCard());
    fill($(".dock .np"), t ? b("full", "", "np", img(t) + two(t), `${L("Открыть песню:")} ` + t.title) + add(t) : "");
    fill($(".dock .mid"), ctl() + bar());
    fill($(".dock .vol"), `${eqB()}${ic("vol")}<input type="range" data-t="vol" min="0" max="100" aria-label="${L("Громкость")}">`);
  } else {
    const mini = $(".mini");
    mini.hidden = !t;
    if (t) fill(mini, `${b("full", "", "np", img(t) + two(t), `${L("Открыть плеер:")} ` + t.title)}${like(t)}${playB()}${b("next", "", "ib", ic("next", "f"), L("Следующая"))}<i data-t="line"></i>`);
    fill($(".tabs"), NAV.map(n => b("go", n[0], onNav(n[0]), ic(n[0]) + n[1])).join(""));
  }
  $$(kind === "pc" ? ".body,.dock,.totop" : "main,.mini,.tabs,.totop").forEach(e => e.inert = open);
  if (open) {
    loadAbout(t);
    backdrop($(".bg", full), t.art || blank(t));
    fill($(".hd", full), `${b("full", "", "ib", ic("down"), L("Свернуть"))}<span class="m">${ctx ? playsFrom(list(ctx.p)) : found2(cur.by) ? why(cur) : cur.by?.includes("try") ? L("Эксперимент: понравится?") : cur.by?.includes("holiday") ? L("Праздничная песня") : L("Сейчас играет")}</span><span class="row0">${sendB(t)}${add(t)}</span>`);
    if (fill($(".art", full), `<img class="cover" src="${esc((t.art || blank(t)).replace("=w480-h480", "=w800-h800"))}" data-id="${esc(t.id)}" alt="">`) && full.on) swap($(".cover", full));
    fill($(".tt", full), `<div class="row"><div>${name}</div>${like(t)}</div>`);
    fill($(".con", full), bar() + ctl(eqB()) + (kind === "pc" ? `<div class="vol">${ic("vol")}<input type="range" data-t="vol" min="0" max="100" aria-label="${L("Громкость")}"></div>` : ""));
    fill($(".one", full), kind === "phone" && cardNow() !== "text" && about.lyrics?.lines?.length ? b("card", "text", "", `<b data-t="nowline"></b><span class="m s">${L("Весь текст")}</span>`) : "");
    fill($(".tabc", full), cardTabs());
    const panel = $(".panel", full), k = cardNow() + t.id;
    if (!held) fill(panel, CARD[cardNow()](t)); // не вырываем песню из руки
    if (panel.key !== k) { panel.key = k; panel.scrollTop = 0; lineNow = -1; move(panel, [{opacity: 0, transform: "translateY(10px)"}, {opacity: 1, transform: "none"}], 260); }
  }
  showFull(full, open, from);
  if (t && shown !== t.id) { if (shown) { swap($(".np img")); rise($$(".np>span")); } shown = t.id; } // сменилась песня
  main.dataset.v = view.v;
  document.title = t && playing ? `${t.title} · ${t.artist}` : "Offloop";
  if (navigator.mediaSession) navigator.mediaSession.playbackState = playing ? "playing" : "paused";
  headView(); eqView(); hiView();
  tellPhone(); tick();
}
function tick() {
  const pos = cur ? (el().track ? el().currentTime : lastPos) || 0 : 0, len = cur?.track.duration || 1, p = Math.min(100, pos / len * 100) + "%";
  $$("[data-t=seek]").forEach(e => { if (!e.held) e.value = pos; e.style.setProperty("--p", e.held ? e.value / len * 100 + "%" : p); e.setAttribute("aria-valuetext", fmt(pos)); });
  $$("[data-t=cur]").forEach(e => e.textContent = fmt(pos)); $$("[data-t=line]").forEach(e => e.style.width = p);
  followText();
  $$("[data-t=vol]").forEach(e => { e.value = cfg.vol; e.style.setProperty("--p", cfg.vol + "%"); });
  $$("[data-t=fade]").forEach(e => { e.value = cfg.fade; e.style.setProperty("--p", cfg.fade / 12 * 100 + "%"); });
  $$("[data-t=fadeL]").forEach(e => e.textContent = cfg.fade ? cfg.fade + ` ${L("с")}` : L("Выключен"));
  $$("[data-t=band]").forEach(e => { const v = e.value = bandsNow()[e.dataset.n]; e.style.setProperty("--p", (v + 12) / 24 * 100 + "%"); });
  $$("[data-t=bandL]").forEach(e => { const v = bandsNow()[e.dataset.n]; e.textContent = v > 0 ? "+" + v : v; });
  $$("[data-t=width]").forEach(e => { e.value = cfg.width; e.style.setProperty("--p", cfg.width / 2 + "%"); });
  $$("[data-t=widthL]").forEach(e => e.textContent = cfg.width ? cfg.width + " %" : L("Моно"));
  drawCurve();
}
let tt;
function toast(m) { clearTimeout(tt); const e = $("#toast"); e.textContent = m; e.hidden = false; if (e.showPopover) { e.hidePopover(); e.showPopover(); } tt = setTimeout(() => e.hidden = true, 3500); } // popover: поверх открытых окон

// ---------- окна
const dlg = () => $("#dlg");
function ask(title, text, yes, then) {
  song = null; dlg().className = "sure"; dlg().html = "";
  dlg().then = then;
  dlg().innerHTML = `<div class="top3"><span class="q">${ic("info")}</span><div><h2>${esc(title)}</h2><p class="m">${esc(text)}</p></div></div><div class="ft">${b("yes", "", "btn", esc(yes))}${b("close", "", "chip tall", L("Отмена"))}</div>`;
  if (!dlg().open) dlg().showModal();
}
function choosePl(id) {
  const t = T.get(id), top = $(".picks", dlg())?.scrollTop || 0, typed = $("form input", dlg())?.value || "", again = dlg().open && dlg().className === "pick";
  song = null; dlg().className = "pick"; dlg().html = "";
  const lists = [...S.playlists].reverse(), free = Object.keys(TOPIC).map(k => TOPIC[k][0]).filter(n => !S.playlists.some(p => p.name === n)).slice(0, 6);
  dlg().innerHTML = b("close", "", "ib shut", ic("wclose"), L("Закрыть")) + (id ? `<div class="np">${img(t)}<span><span class="m s">${L("Добавить в плейлист")}</span><b class="el big1">${esc(t.title)}</b><span class="el m s">${esc(t.artist)}</span></span></div>` : `<h2>${L("Новый плейлист")}</h2>`)
    + (id && lists.length ? `<div class="picks">${lists.map(p => { const on = has(p.tracks, id); return `<button class="pk" data-a="item" data-v="${esc(p.id + "|" + id)}" aria-pressed="${on}">${mosaic(p.tracks)}${count(p)}<span class="tick">${ic(on ? "ok" : "plus")}</span></button>`; }).join("")}</div>` : "")
    + `<form data-id="${esc(id)}"><input class="txt" name="name" maxlength="80" placeholder="${L("Название нового плейлиста")}" aria-label="${L("Название плейлиста")}" autocomplete="off"><button class="btn">${L("Создать")}</button></form>`
    + (free.length && (!id || !lists.length) ? `<p class="m s" style="margin:14px 0 8px">${L("Или выбери готовое название")}</p><div class="chips">${free.map(n => b("plname", n, "chip", esc(n))).join("")}</div>` : "")
    + (id ? `<div class="ft">${b("close", "", "chip tall", L("Готово"))}</div>` : "");
  if (!dlg().open) dlg().showModal();
  if (again) { const l = $(".picks", dlg()); if (l) l.scrollTop = top; $("form input", dlg()).value = typed; }
  if (!id) $("input", dlg()).focus();
}

// ---------- плейлист из другого сервиса: сервер ищет песни, окно показывает, сколько готово
let bringing = null, bringUrl = "", bringTaste = true;
function bringView() {
  const d = dlg(), x = bringing; if (!d.open || d.className !== "bring") return;
  const close = text => `<div class="ft">${b("close", "", "chip tall", text)}</div>`;
  if (x?.busy) return fill(d, `<h2>${L("Переношу")}${x.name ? L(" «") + esc(x.name) + L("»") : "…"}</h2><p class="m" role="status">${x.total ? `${L("Найдено и проверено песен:")} ${x.done} ${L("из")} ${x.total}` : L("Открываю ссылку…")}</p><div class="learn"><i style="width:${x.total ? x.done / x.total * 100 : 3}%"></i></div>${close(L("Спрятать"))}`);
  if (x?.playlist) return fill(d, `<h2>${L("Готово")}</h2><p class="m">${L("«")}${esc(x.name)}${L("»")}. ${L("Песен:")} ${list(x.playlist)?.tracks.length ?? 0} ${L("из")} ${x.total}</p>${x.cut ? `<p class="note">${L("Без входа этот сервис показывает только первые 100 песен. Остальное можно разбить на плейлисты поменьше.")}</p>` : ""}${x.missed.length ? `<p class="m s">${L("Не нашлись в YouTube Music:")}</p><ul class="missed m s">${x.missed.map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}<div class="ft">${b("openpl", x.playlist, "btn", L("Открыть плейлист"))}${b("close", "", "chip tall", L("Закрыть"))}</div>`);
  if (fill(d, `<h2>${L("Перенести плейлист")}</h2><p class="m">${L("Вставь ссылку на плейлист или альбом из Spotify, Apple Music, Deezer или YouTube Music. Он должен быть открыт для всех.")}</p>${x?.error ? `<p class="note">${esc(L(x.error))}</p>` : ""}<form data-form="bring"><input class="txt" name="url" inputmode="url" maxlength="2000" placeholder="https://…" aria-label="${L("Ссылка на плейлист")}" autocomplete="off"><button class="btn">${L("Перенести")}</button></form>${row(L("Учесть в моём вкусе"), L("Offloop начнёт подбирать похожее. Выключи, если плейлист чужой"), sw("bringtaste", "", bringTaste, L("Учесть в моём вкусе")))}${close(L("Отмена"))}`)) $("input", d).value = bringUrl;
}
async function watchBring() {
  while (bringing?.busy) { bringView(); await new Promise(r => setTimeout(r, 700)); bringing = await api("GET", "import").catch(() => bringing); }
  if (bringing?.playlist) { await reload(); pick(); if (!dlg().open || dlg().className !== "bring") toast(`${L("Плейлист перенесён:")} ${bringing.name}`); }
  else if (bringing?.error && !(dlg().open && dlg().className === "bring")) toast(L(bringing.error));
  render(); bringView();
}
// ---------- копия данных и обмен с другим устройством
function saveFile(name, text) {
  if (phone) return phone.save(name, text);
  const l = document.createElement("a"); l.href = URL.createObjectURL(new Blob([text], {type: "application/json"})); l.download = name; l.click(); setTimeout(() => URL.revokeObjectURL(l.href), 5000);
}
async function gained(r) { // что прибавилось после копии или обмена
  await reload(); toast(`${L("Готово. Новых песен в истории:")} ${r.songs}, ${L("любимых:")} ${r.likes}, ${L("плейлистов:")} ${r.lists}`); refresh(); return pick();
}
let swapQR = "", swapTimer;
function swapOff() { clearTimeout(swapTimer); swapQR = ""; api("POST", "swap/close").catch(() => {}); }
function watchSwap() {
  swapTimer = setTimeout(async () => {
    const r = await api("GET", "swap").catch(() => null); if (!swapQR) return;
    if (r?.done) { swapQR = ""; await gained(r.done); return render(); }
    if (r && !r.open) { swapQR = ""; return render(); }
    watchSwap();
  }, 1500);
}
const swapView = () => phone ? row(L("Обменяться с ПК"), L("История, вкус, любимое и плейлисты станут общими. Код покажет ПК: «Настройки» → «Данные и сброс»"), b("swapscan", "", "chip", L("Сканировать")))
  : swapQR ? `<div class="pair"><div class="qr">${swapQR}</div><div><b>${L("Обмен с телефоном")}</b><ol class="steps"><li>${L("Подключи телефон к тому же Wi-Fi.")}</li><li>${L("На телефоне открой «Настройки» → «Данные и сброс».")}</li><li>${L("Нажми «Сканировать» и наведи камеру сюда.")}</li></ol><p class="m s">${L("Если Windows спросит про сеть, разреши доступ в частных сетях. Код действует пять минут.")}</p>${b("swap", "", "chip", L("Спрятать"))}</div></div>`
  : row(L("Обменяться с телефоном"), L("История, вкус, любимое и плейлисты станут общими. Телефон прочитает QR-код"), b("swap", "", "chip", L("Показать код")));

async function setItem(p, id) {
  const at = p.tracks.findIndex(t => t.id === id), on = at < 0;
  await api(on ? "PUT" : "DELETE", `playlists/${p.id}/${encodeURIComponent(id)}`);
  p.tracks = on ? [...p.tracks, T.get(id)] : p.tracks.filter(t => t.id !== id);
  if (!on && ctx?.p === p.id && at <= ctx.n) ctx.n--; // песни сдвинулись, место в очереди то же
}
// ---------- действия
const refresh = () => api("GET", "fresh?lang=" + document.documentElement.lang).then(r => { fresh = know(r.tracks); render(); return loadWeek(); }).catch(() => {});
async function mark(kind, t, on) {
  const l = kind === "like" ? "liked" : "banned", other = kind === "like" ? "banned" : "liked";
  S[l] = S[l].filter(x => x.id !== t.id); if (on) { S[l].unshift(t); S[other] = S[other].filter(x => x.id !== t.id); }
  await api(on ? "PUT" : "DELETE", `marks/${kind}/${encodeURIComponent(t.id)}`);
}
const ACT = {
  go(v) { view.to = null; setTimeout(() => $$(`nav [data-v="${v}"] .i`).forEach(pop)); view.v = v; view.full = false; view.sec = ""; rec = null; if (v === "find" && view.genre) { view.genre = ""; view.list = null; found.lists = []; } if (v === "find") loadStyles(); if (v === "lib" || v === "home") loadLibrary(); if (v === "home" && week?.day !== monday()) loadWeek(); if (v === "lib") catchUp(); if (v === "set") loadTaste(); },
  pl(v) { shutSong(); view.v = "pl"; view.p = +v; view.to = null; plMore = {id: null}; },
  clr(v) { const e = $(`[data-t=${v}]`); e.value = ""; e.dispatchEvent(new Event("input", {bubbles: true})); e.focus(); }, // курсор остаётся: можно сразу искать следующее
  sort() { const l = ["own", "name", "who", "new"]; view.sort = l[(l.indexOf(view.sort) + 1) % l.length]; },
  other6: () => fitting(plMore), addto(v) { ACT.go("find"); view.to = +v; },
  shuffle(v) {
    const p = list(v), l = [...p.tracks]; for (let i = l.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [l[i], l[j]] = [l[j], l[i]]; }
    made.mixed = {id: "mixed", name: p.name, kind: p.kind, tracks: l}; return ACT.plplay("mixed:0");
  },
  rename(v) {
    const p = list(v); song = null; dlg().className = "pick"; dlg().html = "";
    dlg().innerHTML = `<div class="np">${mosaic(p.tracks)}<span><span class="m s">${L("Переименовать")}</span><b class="el big1">${esc(p.name)}</b><span class="el m s">${L("Песен:")} ${p.tracks.length}</span></span></div><form data-form="rename" data-id="${p.id}"><input class="txt" name="name" maxlength="80" value="${esc(p.name)}" aria-label="${L("Название плейлиста")}" autocomplete="off"><button class="btn">${L("Сохранить")}</button></form><div class="ft">${b("close", "", "chip tall", L("Отмена"))}</div>`;
    dlg().showModal(); $("input", dlg()).select();
  },
  put: v => setItem(list(view.to), v), fit: v => setItem(list(view.p), v).then(() => { plMore.tracks = plMore.tracks.filter(t => t.id !== v); }), unput: v => { const p = list(song.from); shutSong(); return setItem(p, v); },
  totop() { $("main").scrollTo({top: 0, behavior: calm() ? "auto" : "smooth"}); }, song: v => openSong(v), share(v) { const t = T.get(v); if (song?.brief) shutSong(); return share(t); }, aboutit() { song.brief = false; songLoad(song); }, one(v) { shutSong(); return start(T.get(v)); },
  later(v) { const t = T.get(v); shutSong(); soon.push(t); toast(`${L("Следующей сыграет «")}${t.title}${L("»")}`); if (!cur?.play) return forward(); },
  queue() { view.card = "next"; view.full = true; },
  jump(v) { const [t] = soon.splice(v, 1); return start(t, {c: ctx}); },
  unsoon(v) { soon.splice(v, 1); }, banit(v) { shutSong(); if (v === cur?.track.id) return ACT.ban(); const t = T.get(v); toast(`${L("«")}${t.title}${L("» больше не включится")}`); return mark("ban", t, true); },
  allnear() { made.near = {id: "near", name: `${L("Похожее на «")}${song.t.title}${L("»")}`, tracks: song.near.tracks}; shutSong(); return ACT.plplay("near:0"); },
  tab(v) { view.tab = v; }, full() { view.full = !view.full; },
  mix(v) {
    if (view.v !== "mix") view.mixFrom = view.v === "find" ? "find" : "lib";
    view.v = "mix"; view.p = v; view.full = false;
    if (!made["mix-" + v] || made["mix-" + v].day !== new Date().toDateString()) loadMix(v);
  },
  weekly() { view.v = "week"; view.full = false; }, unweek() { view.v = "home"; },
  week() { return ctx?.p === week.id ? toggle() : ACT.plplay(`${week.id}:${weekFrom()}`); },
  unmix() { view.v = view.mixFrom; }, again: v => { loadMix(v, true); },
  keepmix: v => ACT.keep("mix-" + v),
  async keep(v) {
    const x = made[v], name = (x.kind === "album" && x.artist ? `${x.artist}: ${x.name}` : x.kind === "week" ? `${x.name}, ${new Date(v.slice(5) + "T12:00").toLocaleDateString(document.documentElement.lang, {day: "numeric", month: "long"})}` : x.name).slice(0, 80), r = await api("POST", "playlists", {name, tracks: x.tracks.map(t => t.id)});
    S.playlists.push({id: r.id, name, tracks: [...x.tracks]}); toast(L("Сохранено в плейлисты"));
  },
  resume(v) {
    const r = unfinished().find(x => x.id === v); if (!r) return;
    if (r.own) return ACT.plplay(r.id + ":" + r.n);
    return ACT.plplay(record("go-" + r.id, r.name, r.tracks, {kind: r.kind}).id + ":" + r.n);
  },
  hist() { ACT.go("lib"); view.tab = "hist"; },
  allfresh() { return ACT.plplay(record("fresh", L("Новое для тебя"), fresh.filter(t => !has(S.history, t.id) && !has(S.banned, t.id)), {kind: "near"}).id + ":0"); },
  all(v) { // любимое или история целиком: список запоминается таким, каким был при нажатии
    made[v] = {id: v, name: v === "like" ? L("Любимое") : L("История"), tracks: v === "like" ? [...S.liked] : uniq(S.history).slice(0, 100)};
    return ACT.plplay(v + ":0");
  },
  playgen: () => ACT.plplay(genList(found.tracks).id + ":0"), mixgen: () => ACT.shuffle(genList(found.tracks).id),
  newgen() {
    const l = found.tracks.filter(t => !found.heard.includes(t.id) && !has(S.history, t.id));
    return l.length ? ACT.shuffle(genList(l).id) : toast(L("Сейчас ничего не нашлось. Попробуй позже."));
  },
  genre(v) { view.songs = false; $("main").scrollTop = 0; view.genre = v; view.list = null; view.q = ""; found.tracks = null; found.lists = []; search(0); },
  card(v) { view.card = v; }, more() { view.more = !view.more; }, line(v) { handsOn = 0; seek(+v); if (!playing) toggle(); },
  artist(v) {
    shutSong();
    if (!["artist", "album"].includes(view.v)) view.from = view.v;
    view.v = "artist"; view.full = false; view.more = view.songs = view.discs = view.near = false; view.artist = {id: v, tracks: []};
    return quiet(artistOf(v)).then(a => { if (view.artist?.id === v) { view.artist = {...a, id: v}; render(); rise($("main").children); } });
  },
  back() { view.v = view.from; view.artist = null; },
  songs() { view.songs = !view.songs; }, discs() { view.discs = true; },
  playwho() { const a = view.artist; return ACT.plplay(record("who-" + a.id.slice(3), a.name, a.tracks, {kind: "artist"}).id + ":0"); },
  mixwho() { const a = view.artist; return ACT.shuffle(record("who-" + a.id.slice(3), a.name, a.tracks, {kind: "artist"}).id); },
  async nearwho() {
    const a = view.artist; view.near = true; render();
    try {
      const r = await api("GET", `artists/${encodeURIComponent(a.id)}/similar`); if (view.artist !== a) return; // страницу уже закрыли
      if (!r.tracks.length) return toast(L("Сейчас ничего не нашлось. Попробуй позже."));
      const id = "near-" + a.id.slice(3); record(id, `${L("Похожее на «")}${a.name}${L("»")}`, know(r.tracks), {kind: "near"});
      await ACT.plplay(id + ":0");
    } finally { view.near = false; }
  },
  album(v) { view.v = "album"; const mine = view.album = {...(view.artist?.releases || []).find(r => r.id === v), id: v}; return loadAlbum(v).then(() => { if (view.album === mine && view.v === "album") { render(); rise($$("main li")); } }, e => { mine.error = e.message; }); },
  unalbum() { view.v = view.artist ? "artist" : view.from; },
  async playalbum(v) { const x = await loadAlbum(v); if (!x.tracks.length) return toast(L("Песни этого альбома сейчас недоступны.")); return ACT.plplay(x.id + ":0"); },
  toggle, next: () => forward(), prev: backward, play: v => start(T.get(v)),
  plplay(v) { const [id, n] = v.split(":"), p = made[id] ? id : +id; return start(list(p).tracks[+n], {c: {p, n: +n}}); },
  async fest(v) {
    ctx = null; fest = v; await pick();
    if (nxt && fest === v) return forward(!!cur?.play);
    if (picking || (fest && fest !== v)) return; // пока искали, нажали другую кнопку
    fest = null; toast(pickError?.message || (WORLDS.includes(v) ? L("Сейчас ничего не нашлось. Попробуй позже.") : FIND[v] ? L("Открытий сейчас не нашлось. Попробуй позже") : L("Праздничных песен сейчас нет"))); return pick(); // музыка не прерывается
  },
  thanked() { if (S.days >= 14 && !cfg.thanked) return change({thanked: true}); },
  nofest() { fest = null; return pick(); },
  eqp() { view.eq = !view.eq; }, eqmore() { view.eq = false; ACT.sec("snd"); },
  hi(v) { view.step = +v; if (+v < 0 && !cfg.welcomed) return change({welcomed: true}); },
  async wow() { // во время музыки кнопка просит именно что-то этакое
    ctx = null;
    if (fest) { fest = null; nxt = null; }
    if (!cur?.play) return forward();
    await pick(nxt ? [nxt.track.id] : [], true); return forward(true);
  },
  async like(v) {
    const t = v ? T.get(v) : cur?.track; if (!t) return;
    const on = !has(S.liked, t.id), done = mark("like", t, on); render();
    if (on) $$(`[data-a=like][data-v="${CSS.escape(t.id)}"]`).forEach(pop);
    await done;
    if (on && t.id === cur?.track.id && cur.by?.includes("try")) await pick(); // эксперимент удался: продолжаем в ту же сторону
  },
  async ban() { if (!cur) return; const t = cur.track; cur.banned = true; await mark("ban", t, true); toast(`${L("«")}${t.title}${L("» больше не включится")}`); await forward(); },
  unban: v => mark("ban", T.get(v), false),
  async bar(v) { // сам артист остаётся в поиске, а играющую песню пропускаем
    shutSong(); S.barred = (await api("PUT", `artists/${encodeURIComponent(v)}/ban`)).barred;
    toast(`${L("Сам больше не включу:")} ${S.barred.find(x => x.id === v)?.name || ""}`); fresh = fresh.filter(t => t.artist_id !== v);
    if (cur?.track.artist_id === v && playing) { cur.banned = true; if (!queued()) await pick(); return forward(); }
    return pick();
  },
  async unbar(v) { S.barred = (await api("DELETE", `artists/${encodeURIComponent(v)}/ban`)).barred; },
  peek() { peek = !peek; render(); $$(".next .row").forEach(swap); }, other: () => pick(nxt ? [nxt.track.id] : []), repick: () => pick(),
  ytlist(v) { view.list = found.lists.find(p => p.id === v); found.tracks = null; search(0); },
  love(v) { const l = cfg.love; return change({love: l.includes(v) ? l.filter(x => x !== v) : [...l, v]}).then(() => pick()); },
  gen(v) { const l = cfg.off; return change({off: l.includes(v) ? l.filter(x => x !== v) : [...l, v]}).then(() => { refresh(); return pick(); }); },
  sec(v) { if (!v) loadTaste(); view.v = "set"; view.full = false; view.sec = v; rec = null; if (v === "goog") google().then(watchGoogle).catch(sayError); if (v === "wow") api("GET", "taste").then(r => { taste = r; render(); $$(".me .bars i, .learn i").forEach((e, i) => move(e, [{transform: "scaleX(0)"}, {transform: "none"}], 600, i * 70)); }).catch(() => {}); },
  win(v) { api("POST", "window/" + v).then(() => setTimeout(askWindow, 200)).catch(() => {}); },
  upgo() { upNow = true; return askUpdate(U.stage === "ready" ? "" : "get"); },
  async upcheck() { await askUpdate("check"); if (!U.version) toast(L("У тебя последняя версия")); },
  gkey() { editKey = !editKey; },
  scan() { scan(); }, noscan() { scanOff(); },
  async pair() { if (pair) return pairOff(); const r = await api("POST", "google/share", {}); pair = r.svg; clearTimeout(pairTimer); pairTimer = setTimeout(() => { pairOff(); render(); }, 120000); },
  gon: () => google("connect").then(watchGoogle), gsync: () => google("sync").then(watchGoogle), gforce: () => google("sync", {force: true}).then(watchGoogle),
  goff() { if (!G.on) return google("off"); pairOff(); ask(L("Отключить Google?"), L("Песни и плейлисты останутся и здесь, и в YouTube, но перестанут меняться вместе.") + (G.guest ? "" : " " + L("Устройства, подключённые по QR-коду, тоже отключатся.")), L("Отключить"), () => google("off")); },
  glist: v => google("list", {id: v, on: !G.lists.find(x => x.remote === v).on}),
  cfg(v) { const i = v.indexOf(":"), k = v.slice(0, i), r = change({[k]: JSON.parse(v.slice(i + 1))}); if (["eq", "lowcut", "highcut"].includes(k)) soundChanged(); return ["power", "rest"].includes(k) ? r.then(() => pick()) : r; },
  flip(k) { const r = change({[k]: !cfg[k]}); if (k === "open") peek = cfg.open; if (k === "noai") return r.then(() => pick()); if (["level", "same", "eqon"].includes(k)) soundChanged(); return r; },
  sleep(v) { sleep = v; left = v * 60; },
  cycle(k) { // плитка на телефоне: следующее значение
    if (k === "sleep") return ACT.sleep(SLEEP[(SLEEP.indexOf(sleep) + 1) % SLEEP.length]);
    const opts = QUICK().find(q => q[2] === k)[3]; if (!opts) return ACT.flip(k);
    return ACT.cfg(k + ":" + JSON.stringify(opts[(opts.findIndex(o => o[0] === cfg[k]) + 1) % opts.length][0]));
  },
  block: v => change({home: cfg.home.map(([k, on]) => [k, k === v ? !on : on])}),
  move(v) { const [i, d] = v.split(":").map(Number), h = cfg.home.map(x => [...x]); [h[i], h[i + d]] = [h[i + d], h[i]]; return change({home: h}); },
  rec(v) { rec = rec === v ? null : v; },
  plname(v) { const i = $("form input", dlg()); i.value = v; i.focus(); },
  bring() { if (!bringing?.busy) bringing = null; const d = dlg(); song = null; d.className = "bring"; d.html = ""; if (!d.open) d.showModal(); bringView(); $("input", d)?.focus(); },
  bringtaste() { bringUrl = $("input", dlg()).value; bringTaste = !bringTaste; bringView(); },
  openpl(v) { dlg().close(); ACT.pl(v); },
  async playmix(k) { if (made["mix-" + k]?.day !== new Date().toDateString()) await loadMix(k); return made["mix-" + k]?.tracks.length ? ACT.plplay(`mix-${k}:0`) : ACT.wow(); },
  async copy() { saveFile(`offloop-${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify(await api("GET", "backup"))); },
  async swap() { if (swapQR) return swapOff(); swapQR = (await api("POST", "swap/open")).svg; watchSwap(); },
  swapscan() { scan("OFFLOOP2|"); },
  add: v => choosePl(v), newpl: () => choosePl(""),
  async item(v) { const i = v.indexOf("|"), id = v.slice(i + 1); await setItem(list(v.slice(0, i)), id); choosePl(id); },
  droppl(v) { const p = list(v); ask(`${L("Удалить «")}${p.name}${L("»?")}`, L("Исчезнет только список. Сами песни и любимое останутся."), L("Удалить"), async () => { await api("DELETE", "playlists/" + p.id); S.playlists = S.playlists.filter(x => x !== p); S.resume = S.resume.filter(r => r.id !== String(p.id)); if (ctx?.p === p.id) ctx = null; view.v = "lib"; }); },
  wipe() { ask(L("Очистить историю?"), L("Offloop забудет, что играло и какие переходы тебе нравятся. Вернуть это нельзя. Любимое и плейлисты останутся."), L("Очистить"), async () => { await api("POST", "history/clear"); S.history = []; past = []; if (cur) cur.play = cur.play && null; await pick(); }); },
  reset() { ask(L("Вернуть обычные настройки?"), L("Вид, звук, клавиши и правила сюрпризов станут как после установки."), L("Вернуть"), async () => { cfg = S.settings = (await api("POST", "settings/reset")).settings; if (graph) wire(); els.forEach(loud); await pick(); }); },
  yes() { const f = dlg().then; dlg().close(); return f?.(); }, close() { dlg().close(); },
  save() { saveFile("offloop-settings.json", JSON.stringify(cfg, null, 2)); },
  open() { $("#file").click(); }
};
async function act(name, v) {
  try { const r = ACT[name]?.(v); render(); await r; render(); } catch (e) { sayError(e); render(); }
}
document.addEventListener("click", e => { // щелчок мимо панели закрывает её
  if (view.eq && e.target.isConnected && !e.target.closest(".eqp,[data-a=eqp],dialog")) {
    view.eq = false; render();
    if (!e.target.closest(".dock,.con")) e.stopImmediatePropagation(); // хотели закрыть, а не включить песню под курсором
  }
});
document.addEventListener("click", e => { const x = e.target.closest("[data-a]"); if (x && x.dataset.a) act(x.dataset.a, x.dataset.v); });
document.addEventListener("submit", async e => {
  e.preventDefault(); const f = e.target;
  if (f.dataset.form === "key") {
    try { await google("client", {id: f.elements.id.value, secret: f.elements.secret.value}); editKey = false; await google("connect"); watchGoogle(); } catch (x) { sayError(x); render(); }
    return;
  }
  if (f.dataset.form === "bring") {
    bringUrl = f.elements.url.value.trim(); if (!bringUrl) return f.elements.url.focus();
    try { bringing = await api("POST", "import", {url: bringUrl, taste: bringTaste}); bringUrl = ""; watchBring(); } catch (x) { bringing = {error: x.message}; bringView(); }
    return;
  }
  const name = f.elements.name.value.trim(), id = f.dataset.id;
  if (!name) return f.elements.name.focus();
  if (f.dataset.form === "rename") {
    try { list(id).name = (await api("PATCH", "playlists/" + id, {name})).name; dlg().close(); } catch (x) { sayError(x); }
    return render();
  }
  try {
    const r = await api("POST", "playlists", {name}); S.playlists.push({id: r.id, name, tracks: []});
    if (id) await ACT.item(r.id + "|" + id); else { dlg().close(); view.v = "pl"; view.p = r.id; }
  } catch (x) { sayError(x); }
  render();
});
let saveTimer, unsaved = {};
const saveSoon = values => { Object.assign(cfg, values); Object.assign(unsaved, values); clearTimeout(saveTimer); saveTimer = setTimeout(() => { change(unsaved); unsaved = {}; }, 400); };
document.addEventListener("input", e => {
  const t = e.target.dataset.t, v = +e.target.value;
  if (t === "seek") { e.target.held = true; tick(); }
  if (t === "vol") { saveSoon({vol: v}); els.forEach(loud); tick(); }
  if (t === "fade") { saveSoon({fade: v}); tick(); }
  if (t === "band") { const bands = [...bandsNow()], own = cfg.eq === "own"; bands[e.target.dataset.n] = v; saveSoon({bands, eq: "own"}); soundChanged(); tick();
    if (!own) $$('[data-a=cfg][data-v^="eq:"]').forEach(x => x.setAttribute("aria-pressed", x.dataset.v === 'eq:"own"')); } // без перерисовки: она вырвала бы ползунок из руки
  if (t === "width") { saveSoon({width: v}); soundChanged(); tick(); }
  if (t === "plq") { view.plq = e.target.value; fill($("[data-t=plr]"), plRows()); }
  if (t === "q") { view.q = e.target.value; view.genre = ""; view.list = null; found.lists = []; search(350); render(); }
});
document.addEventListener("change", async e => {
  if (e.target.dataset.t === "seek") { e.target.held = false; lastPos = +e.target.value; el().currentTime = lastPos; tick(); tellPhone(true); }
  if (e.target.id === "file" && e.target.files[0]) {
    try {
      const values = JSON.parse(await e.target.files[0].text());
      if (values.offloop) { const r = await api("POST", "backup", values); cfg = S.settings = r.settings; if (graph) wire(); els.forEach(loud); await gained(r); }
      else { const r = await api("PATCH", "settings", values); cfg = S.settings = r.settings; if (graph) wire(); els.forEach(loud); toast(r.ignored.length ? L("Настройки загружены, часть значений не подошла") : L("Настройки загружены")); pick(); }
    } catch (x) { toast(x instanceof ApiError ? x.message : L("Это не файл Offloop")); }
    e.target.value = ""; render();
  }
});
document.addEventListener("keydown", e => {
  if (dlg().open || view.step >= 0 || e.ctrlKey || e.altKey || e.metaKey || !S) return;
  if (rec) {
    if (e.code === "Tab") return; e.preventDefault();
    if (e.code !== "Escape" && /^[a-z0-9]+$/i.test(e.code)) {
      const keys = {...cfg.keys}, other = Object.keys(keys).find(k => keys[k] === e.code); if (other) keys[other] = keys[rec]; keys[rec] = e.code; change({keys});
    }
    rec = null; return render();
  }
  if (e.code === "Escape" && view.eq) { view.eq = false; return render(); }
  if (e.code === "Escape" && view.full) { view.full = false; return render(); }
  if (e.repeat || e.target.matches("input") || (e.target.matches("button,a") && /Space|Enter/.test(e.code))) return;
  const k = Object.keys(cfg.keys).find(k => cfg.keys[k] === e.code);
  if (k) { e.preventDefault(); act(k, ""); }
});
let silent = 0;
setInterval(() => {
  // звук завис без ошибки: ждём и открываем песню заново
  const pos = el().currentTime;
  if (playing && cur && el().track && pos === stuckAt) { if (++stuckFor >= stuckMax) broken(L("завис")); } else { if (pos !== stuckAt) stuckMax = 20; stuckFor = 0; }
  stuckAt = pos;
  // на паузе обработка звука засыпает, иначе она считает тишину и тратит батарею. Просыпается в wire()
  if (playing && graph && graph.c.state !== "running") graph.c.resume().catch(() => {}); // телефон мог усыпить обработку сам
  if (playing || !graph) silent = 0; else if (++silent === 3) graph.c.suspend();
  // связи не было: пробуем сами через 5, 10, 20 и дальше каждые 30 секунд
  if (nxt) retryStep = 5;
  if (pickError?.name === "offline" && !picking) {
    if (++retryIn >= retryStep) { retryIn = 0; retryStep = Math.min(30, retryStep * 2); pick().then(() => { if (nxt && !fresh.length) refresh(); }); }
  } else retryIn = 0;
  if (playing && left && !--left) { sleep = "0"; const e = el(); ramp(e, 0, 4, () => { pause(); e.gain = 1; loud(e); render(); toast(L("Таймер сна остановил музыку")); }); }
}, 1000);
addEventListener("pagehide", () => { saveSpot(); if (cur?.heard >= 30) finish(); }); // закрыли в начале песни: это не пропуск
$("#scan").addEventListener("close", scanOff);
dlg().addEventListener("close", () => { if (dlg().open) return; song = null; if (dlg().className === "upd") upLater = U.version; });
addEventListener("focus", catchUp);
addEventListener("focus", () => { if (Date.now() - upSeen > 60000) opened(); });
dlg().addEventListener("click", e => { if (e.target === dlg() && song) dlg().close(); }); // щелчок мимо карточки
$("#hi").addEventListener("cancel", e => { e.preventDefault(); act("hi", -1); });
small.addEventListener("change", render); light.addEventListener("change", render);

(async () => {
  try {
    await load(); view.v = cfg.first; if (view.v === "find") loadStyles(); if (view.v !== "find") loadLibrary();
    if (S.history[0]) cur = {track: S.history[0], heard: 0, play: null, by: S.history[0].by};
    if (cur && S.spot?.id === cur.track.id) lastPos = S.spot.at;
    if (!cfg.welcomed) view.step = 0;
    render(); loadWeek(); media(); phone?.ready?.();
    if (desk) askWindow();
    google().then(watchGoogle).catch(() => {});
    setTimeout(opened, 1500);
    await pick(); refresh();
  } catch (e) { $("#app").innerHTML = `<p class="empty" style="padding:40px">${esc(e.message)}</p>`; }
})();
