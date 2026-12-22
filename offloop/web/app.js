"use strict";
// Интерфейс Offloop. Песни и правила подбора живут на сервере (offloop/app.py), здесь экран и звук.

const $ = (s, e = document) => e.querySelector(s), $$ = (s, e = document) => [...e.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = s => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");
const cap = s => s[0].toUpperCase() + s.slice(1);

const NAME = {near: "похожесть", mood: "настроение", tempo: "темп", genre: "жанр"}, KEYS = () => Object.keys(NAME).filter(k => k !== "tempo" || cfg.sources.includes("audius")); // темп знает только Audius
const GENRE = {electronic: "Электроника", hiphop: "Хип-хоп", rock: "Рок", pop: "Поп", soul: "Соул и фанк", jazz: "Джаз и блюз", folk: "Фолк", ambient: "Эмбиент", classical: "Классика", world: "Музыка мира"};
const GCOL = ["#7b4bb7", "#8a6414", "#b84a33", "#b03a62", "#9a4a1f", "#3565a8", "#4d7a2a", "#26736b", "#5a5470", "#a3455a"];

// ---------- связь с сервером
class ApiError extends Error { constructor(name, text) { super(text); this.name = name; } }
async function api(method, path, body, opt = {}) {
  let r;
  try {
    r = await fetch("/api/" + path, {method, headers: {"X-Offloop": "1", "Content-Type": "application/json"}, body: method === "GET" ? undefined : JSON.stringify(body || {}), ...opt});
  } catch { throw new ApiError("server", "Offloop закрыт. Запусти его снова"); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(j.error || "server", j.text || "Что-то пошло не так");
  return j;
}
const sayError = e => { if (!(e instanceof ApiError)) console.error(e); toast(e instanceof ApiError ? e.message : "Что-то пошло не так"); };

// ---------- приложение Android: шторка, экран блокировки, файлы (android/app/src/main/java)
const phone = window.OffloopPhone;
let told = "", toldLook = "";
function tellPhone(now) {
  if (!phone) return;
  const css = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim(), look = view.full ? "#17151f" : css;
  if (look !== toldLook) phone.look(toldLook = look);
  if (!cur || (!playing && !told)) return; // пока ничего не играло, шторка не нужна
  const t = cur.track, key = t.id + playing;
  if (now || key !== told) { told = key; phone.state(JSON.stringify({title: t.title, artist: t.artist, art: t.art, mirrors: t.mirrors || "", playing, pos: Math.round((el().currentTime || 0) * 1000), len: t.duration * 1000})); }
}
// Кнопка «Назад» на телефоне. false: возвращаться некуда, приложение сворачивается
function goBack() {
  if (dlg().open) dlg().close(); else if (view.full) view.full = false; else if (view.sec) view.sec = ""; else if (view.v === "find" && view.list) { ACT.genre(view.genre); return render(), true; } else if (view.genre) view.genre = "";
  else if (view.v === "pl") view.v = "lib"; else if (view.v !== "home") view.v = "home"; else return false;
  render(); return true;
}

// ---------- состояние
let S = null, cfg = {}, cur = null, nxt = null, picking = null, pickError = null, peek = false, ctx = null;
let playing = false, left = 0, sleep = "0", rec = null, fresh = [], past = [], fails = 0;
const view = {v: "home", tab: "pl", p: null, sec: "", q: "", genre: "", list: null, full: false};
const found = {tracks: null, lists: [], error: "", busy: false};
const T = new Map(); // все песни, которые показаны на экране
const know = l => { l.forEach(t => T.set(t.id, t)); return l; };
const has = (l, id) => l.some(t => t.id === id);

async function load() {
  S = await api("GET", "state"); cfg = S.settings;
  [S.liked, S.banned, S.history, ...S.playlists.map(p => p.tracks)].forEach(know);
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
const EQ = {flat: [0, 0, 0], bass: [7, 0, 0], voice: [-3, 5, 1], soft: [2, -1, -5]};

function wire() {
  if (!graph && window.AudioContext) {
    const c = new AudioContext(), f = (type, freq) => { const x = c.createBiquadFilter(); x.type = type; x.frequency.value = freq; return x; };
    const bands = [f("lowshelf", 140), f("peaking", 1800), f("highshelf", 6000)], comp = c.createDynamicsCompressor();
    els.forEach(e => c.createMediaElementSource(e).connect(bands[0]));
    bands[0].connect(bands[1]).connect(bands[2]).connect(comp).connect(c.destination);
    graph = {c, bands, comp};
  }
  if (graph) {
    EQ[cfg.eq].forEach((v, i) => graph.bands[i].gain.value = v);
    graph.comp.threshold.value = cfg.level ? -26 : 0; graph.comp.ratio.value = cfg.level ? 4 : 1;
    if (graph.c.state === "suspended") graph.c.resume();
  }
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
const source = t => "/api/stream/" + encodeURIComponent(t.id);
function put(e, t) { if (e.track !== t.id) { e.track = t.id; e.src = source(t); } }
const drop = e => { e.pause(); e.track = null; e.removeAttribute("src"); e.load(); };

function sound(t, fadeIn) {
  const old = el(); a ^= 1; const e = el();
  clearInterval(ramps.get(e)); ramps.delete(e);
  put(e, t); if (e.currentTime) e.currentTime = 0;
  lastPos = 0;
  if (!old.paused && !old.ended) ramp(old, 0, fadeIn || 0.25, () => drop(old)); else drop(old);
  e.gain = fadeIn ? 0 : 1; loud(e); if (fadeIn) ramp(e, 1, fadeIn);
  resume();
}
function resume() {
  wire(); playing = true;
  el().play().catch(e => { if (e.name === "NotAllowedError") { playing = false; render(); toast("Нажми «Играть», чтобы включить звук"); } });
}
function pause() { playing = false; els.forEach(e => e.pause()); }

els.forEach(e => {
  e.addEventListener("timeupdate", () => {
    if (e !== el() || !cur) return;
    const d = e.currentTime - lastPos; if (d > 0 && d < 2) cur.heard += d;
    lastPos = e.currentTime; tick();
    const rest = e.duration - e.currentTime;
    if (!playing || !(e.duration > 0)) return;
    const q = queued()?.t || (cfg.after === "stop" && ctx ? null : nxt?.track);
    if (rest < 25 && q) put(els[a ^ 1], q); // следующая песня загружается заранее
    if (cfg.fade && rest <= cfg.fade && e.duration > cfg.fade * 3 && !cur.leaving) { cur.leaving = true; forward(true); }
  });
  e.addEventListener("ended", () => { if (e === el() && !cur?.leaving) forward(true); });
  e.addEventListener("playing", () => { if (e === el()) { fails = 0; tellPhone(true); } });
  e.addEventListener("error", () => { if (e === el() && e.track && playing) broken(e.error?.message || "код " + e.error?.code); else if (e !== el()) e.track = null; });
});
let stuckAt = -1, stuckFor = 0, retryIn = 0, retryStep = 5;
async function broken(why) {
  const t = cur.track, e = el(), pos = lastPos;
  console.info(`Offloop: сбой звука (${why}) на ${Math.round(pos)} с, ${t.id}`);
  stuckFor = 0;
  if (!cur.retried) { // связь могла моргнуть: продолжаем ту же песню с того же места
    cur.retried = true;
    e.src = source(t) + "?again"; e.currentTime = pos;
    e.play().catch(() => {});
    return;
  }
  try {
    await api("POST", `tracks/${encodeURIComponent(t.id)}/check`);
    if (cur.track !== t) return;
    if (++fails >= 4) { pause(); render(); return toast("Песни не открываются. Попробуй немного позже"); }
    toast(`«${t.title}» сейчас недоступна, включаю другую`);
    if (nxt?.track.id === t.id) await pick();
    forward();
  } catch (e) { pause(); el().track = null; render(); sayError(e); }
}

// ---------- очередь
const list = id => S.playlists.find(p => p.id === +id);
function queued() {
  const p = ctx && list(ctx.p); if (!p) return null;
  const all = p.tracks.map((t, n) => ({t, n})).filter(x => !has(S.banned, x.t.id));
  return all.find(x => x.n > ctx.n) || (cfg.after === "loop" ? all[0] : null) || null;
}
function pick(skip = []) {
  nxt = null; pickError = null; peek = cfg.open;
  const mine = picking = api("POST", "next", {now: cur?.track.id ?? null, hold: cfg.hold, skip}).then(r => {
    if (picking !== mine) return;
    know([r.track]); nxt = r;
    if (r.released.length) toast(`Не нашлось песен с таким сочетанием. Отпускаю: ${r.released.map(k => NAME[k]).join(", ")}`);
  }).catch(e => { if (picking === mine) pickError = e; }).finally(() => { if (picking === mine) { picking = null; render(); } });
  render();
  return mine;
}
function finish() {
  if (!cur?.play) return;
  api("POST", `plays/${cur.play}/end`, {heard: cur.heard}, {keepalive: true}).catch(() => {});
}
async function start(t, {by = [], jump = false, c = null, fadeIn = 0, back = false} = {}) {
  finish();
  const prev = cur?.track.id ?? null;
  if (cur && !back && prev !== t.id) past.push(cur.track);
  const mine = cur = {track: t, heard: 0, play: null}; ctx = c;
  sound(t, fadeIn);
  if (S.history[0]?.id !== t.id || by.length) S.history.unshift({...t, by});
  nxt = null; media(); render();
  try {
    const r = await api("POST", "plays", {track: t.id, prev, by, jump});
    mine.play = r.id; if (cur !== mine) return api("POST", `plays/${r.id}/end`, {heard: mine.heard});
    await pick();
  } catch (e) { sayError(e); }
}
async function forward(auto) {
  const fadeIn = auto ? cfg.fade : 0, q = queued();
  if (q) return start(q.t, {c: {p: ctx.p, n: q.n}, fadeIn});
  if (auto && ctx && cfg.after === "stop") { ctx = null; playing = false; render(); return toast("Плейлист закончился"); }
  if (!nxt && picking) await picking;
  if (!nxt) await pick();
  if (nxt) return start(nxt.track, {by: nxt.by, jump: !!cur, fadeIn});
  pause(); render(); toast(pickError?.message || "Нечего включить. Проверь жанры в настройках");
}
function backward() {
  if (el().currentTime > 5 || !past.length) { el().currentTime = 0; lastPos = 0; return tick(); }
  start(past.pop(), {back: true});
}
const seek = s => { lastPos = s; el().currentTime = s; tick(); tellPhone(true); };
function toggle() {
  if (!cur) return forward();
  if (playing) return pause();
  if (!cur.play || !el().track) return start(cur.track, {back: true, c: ctx});
  resume();
}

// ---------- кнопки мультимедиа, гарнитура, экран блокировки
function media() {
  if (!navigator.mediaSession || !cur) return;
  const t = cur.track;
  navigator.mediaSession.metadata = new MediaMetadata({title: t.title, artist: t.artist, artwork: t.art ? [{src: t.art, sizes: "480x480"}] : []});
}
if (navigator.mediaSession) for (const [k, f] of Object.entries({play: toggle, pause: toggle, nexttrack: () => forward(), previoustrack: backward, seekto: d => seek(d.seekTime)}))
  navigator.mediaSession.setActionHandler(k, d => { f(d); render(); });

// ---------- кирпичики интерфейса
const I = {home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>', find: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.500 4.500"/>', lib: '<path d="M5 4v16M10 4v16M15 4.500l4 15"/>', set: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>', heart: '<path d="M12 20S4 15 4 9.200A4.200 4.200 0 0 1 12 7a4.200 4.200 0 0 1 8 2.200C20 15 12 20 12 20z"/>', play: '<path d="M8 5l11 7-11 7z"/>', pause: '<path d="M8 6v12M16 6v12" stroke-width="4"/>', next: '<path d="M6 6l9 6-9 6zM18 6v12"/>', prev: '<path d="M18 6l-9 6 9 6zM6 6v12"/>', no: '<circle cx="12" cy="12" r="8"/><path d="M6.500 6.500l11 11"/>', down: '<path d="M6 9l6 6 6-6"/>', plus: '<path d="M12 5v14M5 12h14"/>', look: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>', kbd: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8"/>', box: '<path d="M4 8h16v12H4zM3 4h18v4H3zM10 12h4"/>', info: '<circle cx="12" cy="12" r="8"/><path d="M12 11v5M12 8h.01"/>', vol: '<path d="M4 10v4h4l5 4V6L8 10zM17 9a4 4 0 0 1 0 6"/>', dice: '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M8.500 8.500h.01M15.500 8.500h.01M12 12h.01M8.500 15.500h.01M15.500 15.500h.01" stroke-width="2.800"/>'};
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
}
document.addEventListener("error", e => nextArt(e.target), true);
setInterval(() => { // сервер молчит дольше 4 секунд: не ждём его
  for (const x of $$("img[data-id]")) {
    const r = x.getBoundingClientRect();
    if (x.complete || !r.width || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) x.since = 0;
    else if (!x.since) x.since = Date.now(); else if (Date.now() - x.since > 4000) nextArt(x);
  }
}, 1000);
document.addEventListener("load", e => { const x = e.target, t = x.tagName === "IMG" && x.dataset.try && T.get(x.dataset.id); if (t) t.art = x.src; }, true);
const two = (t, sub) => `<span><b class="el">${esc(t.title)}</b><span class="el m s">${esc(sub || t.artist)}</span></span>`;
const count = p => `<span><b class="el">${esc(p.name)}</b><span class="el m s">Песен: ${p.tracks.length}</span></span>`;
const playB = () => b("toggle", "", "play", ic(playing ? "pause" : "play", playing ? "" : "f"), playing ? "Пауза" : "Играть");
const like = t => { const on = has(S.liked, t.id); return b("like", t.id, "ib " + (on ? "on" : ""), ic("heart", on ? "f" : ""), on ? "Убрать из любимого" : "В любимое"); };
const add = t => b("add", t.id, "ib", ic("plus"), "Добавить в плейлист");
const ctl = () => `<div class="ctl">${b("ban", "", "ib", ic("no"), "Больше не включать", !cur)}${b("prev", "", "ib", ic("prev", "f"), "Предыдущая", !cur)}${playB()}${b("next", "", "ib", ic("next", "f"), "Следующая")}${cur ? like(cur.track) : b("", "", "ib", ic("heart"), "В любимое", true)}</div>`;
const bar = () => `<div class="time"><span data-t="cur"></span><input type="range" data-t="seek" min="0" max="${cur?.track.duration || 1}" aria-label="Позиция в песне" ${cur ? "" : "disabled"}><span>${fmt(cur?.track.duration || 0)}</span></div>`;
const row1 = (t, act = "play", v = t.id, sub) => `<li class="tr ${t.id === cur?.track.id ? "on" : ""}">${b(act, v, "", img(t) + two(t, sub))}${add(t)}${like(t)}</li>`;
const link = t => /^https:\/\/(audius\.co|music\.youtube\.com)\//.test(t.link || "") ? `<a class="src" href="${esc(t.link)}" target="_blank" rel="noreferrer">Открыть в ${t.id.startsWith("yt:") ? "YouTube Music" : "Audius"}</a>` : "";

function nextCard() {
  const q = queued();
  if (q) return `<div class="next"><div class="row">${img(q.t)}${two(q.t)}</div><p class="m s keep">Играет плейлист «${esc(list(ctx.p).name)}»</p>${b("wow", "", "chip", "Лучше удиви меня")}</div>`;
  const chips = `<p class="m s keep">Что оставить от этой песни?</p><div class="chips">${tabB("hold", "auto", cfg.hold === null, "Само")}${KEYS().map(k => tabB("hold", k, !!cfg.hold?.includes(k), cap(NAME[k]))).join("")}</div>`;
  if (pickError) return `<div class="next"><p>${pickError.name === "empty" ? "Нечего включить: все жанры выключены или песни отдыхают." : esc(pickError.message)}</p><div class="lk">${b("repick", "", "", "Попробовать снова")}${b("sec", "wow", "", "Жанры")}</div></div>`;
  const by = nxt?.by.map(k => NAME[k]).join(" и ");
  const face = nxt && peek ? img(nxt.track) + two(nxt.track) : `<div class="q">${ic("dice")}</div><span><b class="w6">Сюрприз</b><span class="m s blk">${!nxt ? "Подбираю…" : by ? "Общее с этой: " + by : "Совсем другая песня"}</span></span>`;
  return `<div class="next"><div class="row">${face}</div>${cur ? chips : ""}<div class="lk">${b("peek", "", "", peek ? "Спрятать" : "Подсмотреть", "", !nxt)}${b("other", "", "", "Взять другую", "", !nxt)}</div></div>`;
}

// ---------- страницы
const uniq = l => [...new Map([...l].reverse().map(t => [t.id, t])).values()].reverse();
const PAGE = {
  home() {
    const h = new Date().getHours(), hi = h < 5 ? "Доброй ночи" : h < 12 ? "Доброе утро" : h < 18 ? "Добрый день" : "Добрый вечер";
    const recent = uniq(S.history).filter(t => !has(S.banned, t.id)).slice(0, 6), news = fresh.filter(t => !has(S.history, t.id) && !has(S.banned, t.id)).slice(0, 8), first = !S.history.length;
    const part = {
      wow: () => `<div class="wow"><div class="q">${ic("dice")}</div><div><h2>Удиви меня</h2><p class="m">Песня, которой ты не ждёшь, и никаких повторов по кругу</p>${b("wow", "", "btn", ic("play", "f") + "Включить")}</div></div>` + (first ? `<h2>Что тебе обычно нравится?</h2><p class="m">Можно выбрать несколько жанров или сразу нажать «Включить».</p><div class="chips" style="margin-top:12px">${S.genres.map(g => tabB("love", g, cfg.love.includes(g), GENRE[g])).join("")}</div>` : ""),
      recent: () => recent.length ? `<h2>Недавно играло</h2><div class="tiles">${recent.map(t => b("play", t.id, "tile", img(t) + `<span class="el">${esc(t.title)}</span>`)).join("")}</div>` : "",
      fresh: () => news.length ? `<h2>Новое для тебя</h2><div class="shelf">${news.map(t => b("play", t.id, "cv", img(t) + two(t))).join("")}</div>` : "",
      pls: () => S.playlists.length ? `<h2>Твои плейлисты</h2><div class="shelf">${S.playlists.map(p => b("pl", p.id, "cv", img(p.tracks[0]) + count(p))).join("")}</div>` : ""};
    return `<h1>${hi}</h1>` + cfg.home.filter(x => x[1]).map(x => part[x[0]]()).join("");
  },
  find: () => `<h1>Поиск</h1><label class="find">${ic("find")}<input data-t="q" placeholder="Песня или артист" aria-label="Поиск музыки" autocomplete="off" maxlength="200"></label><div data-t="res" aria-live="polite"></div>`,
  lib() {
    const t = view.tab, body = {
      pl: () => `${b("newpl", "", "btn", ic("plus") + "Новый плейлист")}` + (S.playlists.length ? `<ul style="margin-top:14px">${S.playlists.map(p => `<li class="tr">${b("pl", p.id, "", img(p.tracks[0]) + count(p))}</li>`).join("")}</ul>` : '<p class="empty">Пока пусто. Песню можно добавить в плейлист кнопкой с плюсом.</p>'),
      like: () => S.liked.length ? `<ul>${S.liked.map(t => row1(t)).join("")}</ul>` : '<p class="empty">Нажми на сердце у песни, и она появится здесь.</p>',
      hist: () => S.history.length ? `<ul>${S.history.slice(0, 100).map(t => row1(t, "play", t.id, t.artist + (t.by.length ? ", общее: " + t.by.map(k => NAME[k]).join(" и ") : ""))).join("")}</ul>` : '<p class="empty">Здесь появится всё, что ты слушал.</p>'.replace("ты слушал", "уже играло")};
    return `<h1>Медиатека</h1><div class="chips" style="margin:16px 0">${tabB("tab", "pl", t === "pl", "Плейлисты")}${tabB("tab", "like", t === "like", "Любимое")}${tabB("tab", "hist", t === "hist", "История")}</div>${body[t]()}`;
  },
  pl() {
    const p = list(view.p);
    if (!p) return PAGE.lib();
    return `<div class="hero">${img(p.tracks[0])}<div><h1>${esc(p.name)}</h1><p class="m" style="margin:4px 0 12px">Песен: ${p.tracks.length}</p><div class="chips">${b("plplay", p.id + ":0", "btn", ic("play", "f") + "Слушать", "", !p.tracks.length)}${b("droppl", p.id, "chip tall", "Удалить")}</div></div></div>`
      + (p.tracks.length ? `<ul>${p.tracks.map((t, n) => row1(t, "plplay", p.id + ":" + n)).join("")}</ul>` : '<p class="empty">Здесь пока нет песен. Нажми плюс у любой песни, чтобы добавить её сюда.</p>');
  },
  set() {
    const s = SEC[view.sec];
    if (s) return b("sec", "", "backb", ic("down", "left") + "Настройки") + `<h1>${s[1]}</h1>` + s[3]();
    return `<h1>Настройки</h1><div style="margin:14px -10px 0">${Object.entries(SEC).filter(([k]) => k !== "keys" || !small.matches).map(([k, x]) => b("sec", k, "sec", `<span class="ico">${ic(x[0])}</span><span><b class="el">${x[1]}</b><span class="el m s">${esc(x[2]())}</span></span>`)).join("")}</div>`;
  }
};
function results() {
  if (!view.q && !view.genre) return `<div class="gen">${S.genres.map((g, i) => `<button data-a="genre" data-v="${g}" style="background:${GCOL[i]}">${GENRE[g]}</button>`).join("")}</div>`;
  const head = view.list ? b("genre", view.genre, "backb", ic("down", "left") + GENRE[view.genre]) + `<h2 style="margin-top:0">${esc(view.list.title)}</h2>`
    : view.genre ? b("genre", "", "backb", ic("down", "left") + "Все жанры") + `<h2 style="margin-top:0">${GENRE[view.genre]}</h2>` : "";
  const shelf = !view.list && found.lists.length ? `<div class="shelf">${found.lists.map(p => b("ytlist", p.id, "cv", (p.art ? `<img src="${esc(p.art)}" alt="" loading="lazy">` : `<span class="noart">${ic("lib")}</span>`) + `<span><b class="el">${esc(p.title)}</b></span>`)).join("")}</div><h2>Песни</h2>` : "";
  if (found.busy) return head + '<p class="empty">Ищу…</p>';
  if (found.error) return head + `<p class="empty">${esc(found.error)}</p>`;
  return head + shelf + (found.tracks?.length ? `<ul>${found.tracks.map(t => row1(t)).join("")}</ul>` : '<p class="empty">Ничего не нашлось. Попробуй другое название.</p>');
}
let searchTimer, searchNo = 0;
function search(wait) {
  clearTimeout(searchTimer); const no = ++searchNo, q = view.q.trim();
  found.busy = !!(q || view.genre); found.error = "";
  if (!found.busy) return;
  searchTimer = setTimeout(async () => {
    try { const r = await api("GET", "search?" + new URLSearchParams(view.list ? {list: view.list.id, genre: view.genre} : view.genre ? {genre: view.genre} : {q})); if (no !== searchNo) return; found.tracks = know(r.tracks); if (!view.list) found.lists = r.lists; }
    catch (e) { if (no !== searchNo) return; found.error = e.message; }
    found.busy = false; render();
  }, wait);
}

// ---------- настройки: иконка, название, что сейчас выбрано, содержимое
const row = (n, sub, c) => `<div class="set"><span><b>${n}</b>${sub ? `<br><span class="m s">${sub}</span>` : ""}</span>${c}</div>`;
const col = (n, sub, c) => `<div class="set col"><b>${n}</b>${sub ? `<br><span class="m s">${sub}</span>` : ""}${c}</div>`;
const sw = (act, v, on, n) => `<button class="sw" role="switch" aria-checked="${on}" aria-label="${n}" data-a="${act}" data-v="${v}"></button>`;
const flip = (k, n, sub) => row(n, sub, sw("flip", k, cfg[k], n));
const seg = (k, opts, now = cfg[k]) => `<div class="chips">${opts.map(([v, n]) => tabB("cfg", k + ":" + JSON.stringify(v), now === v, n)).join("")}</div>`;
const POWER = [["min", "Мягкий"], ["mid", "Разный"], ["max", "Сильный"]], THEME = [["dark", "Тёмная"], ["light", "Светлая"], ["auto", "Как в системе"]];
const HOTS = [["#ffb84d", "Янтарный"], ["#5fd6a8", "Мятный"], ["#6db8ff", "Голубой"], ["#ff8fb1", "Розовый"], ["#b79cff", "Сиреневый"]];
const BLOCK = {wow: "Удиви меня", recent: "Недавно играло", fresh: "Новое для тебя", pls: "Твои плейлисты"};
const DO = {toggle: "Играть или пауза", next: "Следующая", prev: "Предыдущая", wow: "Удиви меня", like: "В любимое", ban: "Больше не включать"};
const keyName = c => ({Space: "Пробел", ArrowRight: "→", ArrowLeft: "←", ArrowUp: "↑", ArrowDown: "↓"}[c] || c.replace(/^Key|^Digit/, ""));
const label = (l, v) => l.find(x => x[0] === v)[1];
const SOURCE = {youtube: ["YouTube Music", "Почти вся известная музыка. Без аккаунта"], audius: ["Audius", "Открытый каталог независимых артистов"]};
const SEC = {
  wow: ["dice", "Сюрпризы", () => `${label(POWER, cfg.power)}, ${cfg.rest ? `повтор не раньше ${cfg.rest} дн.` : "только новые песни"}`, () =>
    col("Насколько удивлять", "Мягкий сюрприз ближе к текущей песне, сильный дальше всего", seg("power", POWER))
    + col("Что оставлять от песни", "«Само»: Offloop пробует разное и запоминает, что тебе нравится", `<div class="chips">${tabB("hold", "auto", cfg.hold === null, "Само")}${KEYS().map(k => tabB("hold", k, !!cfg.hold?.includes(k), cap(NAME[k]))).join("")}</div>`)
    + flip("open", "Сразу показывать следующую", "Если сюрпризы не нужны")
    + col("Повторять песни, которые уже играли", "Касается только сюрпризов. Сам ты можешь включить любую песню", seg("rest", [[0, "Никогда"], [1, "Через день"], [3, "3 дня"], [7, "7 дней"], [30, "30 дней"]]))
    + col("Когда плейлист закончился", "", seg("after", [["wow", "Удивлять"], ["loop", "Начать сначала"], ["stop", "Остановиться"]]))
    + col("Жанры для сюрпризов", "Выключенные не попадут в сюрпризы и новое", `<div class="chips">${S.genres.map(g => tabB("gen", g, !cfg.off.includes(g), GENRE[g])).join("")}</div>`)],
  from: ["lib", "Откуда брать музыку", () => cfg.sources.map(s => SOURCE[s][0]).join(" и "), () =>
    Object.entries(SOURCE).map(([k, [n, sub]]) => row(n, sub, sw("source", k, cfg.sources.includes(k), n))).join("")],
  look: ["look", "Вид", () => `${label(THEME, cfg.theme)} тема, ${label(HOTS, cfg.hot).toLowerCase()} цвет`, () =>
    col("Тема", "", seg("theme", THEME))
    + col("Цвет кнопок", "", `<div class="dots">${HOTS.map(([c, n]) => `<button class="dot" style="--d:${c}" data-a="cfg" data-v="${esc("hot:" + JSON.stringify(c))}" aria-pressed="${cfg.hot === c}" aria-label="${n}" title="${n}"></button>`).join("")}</div>`)
    + col("Размер текста", "", seg("size", [["small", "Меньше"], ["mid", "Обычный"], ["big", "Больше"]]))
    + (small.matches ? "" : flip("right", "Колонка «Дальше» справа", "Песня и сюрприз всегда на виду"))
    + col("С чего начинать", "Экран при запуске", seg("first", [["home", "Главная"], ["find", "Поиск"], ["lib", "Медиатека"]]))
    + "<h2>Блоки на главной</h2>" + cfg.home.map(([k, on], i) => row(BLOCK[k], "", `<span class="ord">${b("move", i + ":-1", "ib", ic("down", "up"), "Выше: " + BLOCK[k], !i)}${b("move", i + ":1", "ib", ic("down"), "Ниже: " + BLOCK[k], i === cfg.home.length - 1)}${sw("block", k, on, BLOCK[k])}</span>`)).join("")],
  snd: ["vol", "Звук", () => sleep !== "0" ? `Таймер сна: ${Math.ceil(left / 60)} мин` : cfg.fade ? `Плавный переход ${cfg.fade} с` : "Без плавного перехода", () =>
    col("Плавный переход между песнями", '<span data-t="fadeL"></span>', '<input type="range" data-t="fade" min="0" max="12" aria-label="Плавный переход, секунды">')
    + flip("level", "Выравнивать громкость", "Громкие места тише, тихие слышнее")
    + col("Эквалайзер", "", seg("eq", [["flat", "Ровно"], ["bass", "Больше баса"], ["voice", "Голос"], ["soft", "Мягко"]]))
    + col("Таймер сна", "Идёт, пока играет музыка", `<div class="chips">${[["0", "Выключен"], ["15", "15 минут"], ["30", "30 минут"], ["60", "1 час"]].map(([v, n]) => tabB("sleep", v, sleep === v, n)).join("")}</div>`)],
  keys: ["kbd", "Клавиши", () => `Удиви меня: ${keyName(cfg.keys.wow)}, пауза: ${keyName(cfg.keys.toggle)}`, () => `<p class="m" style="margin:10px 0">Нажми на клавишу справа, затем новую на клавиатуре.</p>` + Object.keys(DO).map(k => row(DO[k], "", b("rec", k, "chip key " + (rec === k ? "rec" : ""), rec === k ? "Нажми…" : esc(keyName(cfg.keys[k])), DO[k] + ": изменить клавишу"))).join("")],
  data: ["box", "Данные и сброс", () => S.banned.length ? `Не включаем песен: ${S.banned.length}` : "Всё хранится на этом устройстве", () =>
    row("Сохранить настройки в файл", "Чтобы перенести на другое устройство", b("save", "", "chip", "Сохранить"))
    + row("Загрузить настройки из файла", "", b("open", "", "chip", "Выбрать файл"))
    + row("Очистить историю", "Offloop забудет, что играло и чему научился", b("wipe", "", "chip", "Очистить"))
    + row("Вернуть обычные настройки", "Музыка и плейлисты останутся", b("reset", "", "chip", "Вернуть"))
    + "<h2>Больше не включать</h2>" + (S.banned.length ? `<ul>${S.banned.map(t => `<li class="set">${two(t)}${b("unban", t.id, "chip", "Вернуть")}</li>`).join("")}</ul>` : '<p class="empty" style="padding-top:0">Пусто. Сюда попадают песни после кнопки «Больше не включать».</p>')],
  about: ["info", "О программе", () => "Offloop " + S.version, () =>
    row("Музыка", "YouTube Music и открытый каталог Audius. Права принадлежат артистам, ссылка на страницу песни есть в плеере. Offloop не связан с Google и YouTube.", "")
    + row("Данные", "Настройки и история хранятся только на этом устройстве. Рекламы и слежки нет. YouTube и Audius видят запросы песен и твой IP-адрес, но не твоё имя: вход не нужен.", "")
    + row("Лицензия", "Свободная программа, GPL-3.0. Поставляется без гарантий.", "")]
};

// ---------- отрисовка: меняем только те части, где что-то изменилось
const small = matchMedia("(max-width:760px)"), light = matchMedia("(prefers-color-scheme:light)");
const NAV = [["home", "Главная"], ["find", "Поиск"], ["lib", "Медиатека"], ["set", "Настройки"]];
const onNav = k => view.v === k || (k === "lib" && view.v === "pl") ? "on" : "";
function fill(e, html) {
  if (!e || e.html === html) return false;
  const f = document.activeElement, inside = e.contains(f) && f.dataset.a !== undefined ? `[data-a="${CSS.escape(f.dataset.a)}"][data-v="${CSS.escape(f.dataset.v)}"]` : null;
  e.innerHTML = e.html = html;
  if (inside) $(inside, e)?.focus({preventScroll: true});
  return true;
}
let pageKey = "";
function render() {
  if (!S) return;
  const app = $("#app"), kind = small.matches ? "phone" : "pc", d = document.documentElement;
  d.dataset.theme = cfg.theme === "auto" ? (light.matches ? "light" : "dark") : cfg.theme; d.style.setProperty("--hot", cfg.hot);
  if (app.dataset.kind !== kind) {
    app.dataset.kind = kind; pageKey = "";
    app.innerHTML = kind === "pc" ? '<div class="body"><nav class="side" aria-label="Разделы"></nav><main class="scroll"></main><aside class="right" aria-label="Сейчас играет"></aside></div><footer class="dock"></footer>' : '<main class="scroll"></main><div class="mini"></div><nav class="tabs" aria-label="Разделы"></nav><div class="full" role="dialog" aria-label="Плеер"></div>';
  }
  app.className = `${kind} ${cfg.size} ${cfg.right ? "" : "noright"}`;
  if (view.v === "pl" && !list(view.p)) view.v = "lib";
  const main = $("main"), key = [view.v, view.tab, view.p, view.sec].join(), top = key === pageKey ? main.scrollTop : 0;
  if (fill(main, PAGE[view.v]()) || key !== pageKey) main.scrollTop = top;
  pageKey = key;
  if (view.v === "find") { const q = $("[data-t=q]"); if (q.value !== view.q && document.activeElement !== q) q.value = view.q; fill($("[data-t=res]"), results()); }
  const t = cur?.track, name = t ? `<b class="el big1">${esc(t.title)}</b><span class="el m">${esc(t.artist)}</span>` : '<b class="el big1">Ничего не играет</b><span class="m">Нажми «Удиви меня»</span>';
  const art = t ? img(t) : `<span class="noart huge">${ic("dice")}</span>`;
  if (kind === "pc") {
    fill($(".side"), `<div class="logo">Offloop</div>${NAV.map(n => b("go", n[0], "nav " + onNav(n[0]), ic(n[0]) + n[1])).join("")}${S.playlists.length ? "<h3>Плейлисты</h3>" : ""}${S.playlists.map(p => b("pl", p.id, "pl", img(p.tracks[0]) + `<span class="el">${esc(p.name)}</span>`)).join("")}`);
    fill($(".right"), `${art}<div class="nm">${name}${t ? link(t) : ""}</div><h3>Дальше</h3>${nextCard()}`);
    fill($(".dock"), `<div class="np">${t ? img(t) + two(t) + add(t) : ""}</div><div>${ctl()}${bar()}</div><div class="vol">${ic("vol")}<input type="range" data-t="vol" min="0" max="100" aria-label="Громкость"></div>`);
  } else {
    const mini = $(".mini"), full = $(".full");
    mini.hidden = !t; full.hidden = !(view.full && t);
    $$("main,.mini,.tabs").forEach(e => e.inert = !full.hidden);
    if (t) fill(mini, `${b("full", "", "np", img(t) + two(t), "Открыть плеер: " + t.title)}${playB()}${b("next", "", "ib", ic("next", "f"), "Следующая")}<i data-t="line"></i>`);
    fill($(".tabs"), NAV.map(n => b("go", n[0], onNav(n[0]), ic(n[0]) + n[1])).join(""));
    if (!full.hidden) {
      const y = full.scrollTop;
      fill(full, `<img class="blur" src="${esc(t.art || blank(t))}" data-id="${esc(t.id)}" alt=""><div class="hd">${b("full", "", "ib", ic("down"), "Свернуть")}<span class="m">${ctx ? "Плейлист «" + esc(list(ctx.p)?.name) + "»" : "Сейчас играет"}</span>${add(t)}</div>${art}<div class="tt">${name}</div>${bar()}${ctl()}${nextCard()}${link(t)}`);
      full.scrollTop = y;
    }
  }
  document.title = t && playing ? `${t.title} · ${t.artist}` : "Offloop";
  if (navigator.mediaSession) navigator.mediaSession.playbackState = playing ? "playing" : "paused";
  tellPhone(); tick();
}
function tick() {
  const pos = cur ? el().currentTime || 0 : 0, len = cur?.track.duration || 1, p = Math.min(100, pos / len * 100) + "%";
  $$("[data-t=seek]").forEach(e => { if (!e.held) e.value = pos; e.style.setProperty("--p", e.held ? e.value / len * 100 + "%" : p); e.setAttribute("aria-valuetext", fmt(pos)); });
  $$("[data-t=cur]").forEach(e => e.textContent = fmt(pos)); $$("[data-t=line]").forEach(e => e.style.width = p);
  $$("[data-t=vol]").forEach(e => { e.value = cfg.vol; e.style.setProperty("--p", cfg.vol + "%"); });
  $$("[data-t=fade]").forEach(e => { e.value = cfg.fade; e.style.setProperty("--p", cfg.fade / 12 * 100 + "%"); });
  $$("[data-t=fadeL]").forEach(e => e.textContent = cfg.fade ? cfg.fade + " с" : "Выключен");
}
let tt;
function toast(m) { clearTimeout(tt); const e = $("#toast"); e.textContent = m; e.hidden = false; tt = setTimeout(() => e.hidden = true, 3500); }

// ---------- окна
const dlg = () => $("#dlg");
function ask(title, text, yes, then) {
  dlg().then = then;
  dlg().innerHTML = `<h2>${esc(title)}</h2><p class="m">${esc(text)}</p><div class="ft">${b("yes", "", "btn", esc(yes))}${b("close", "", "chip tall", "Отмена")}</div>`;
  if (!dlg().open) dlg().showModal();
}
function choosePl(id) {
  const t = T.get(id);
  dlg().innerHTML = `<h2>${id ? "Добавить в плейлист" : "Новый плейлист"}</h2>${id ? `<p class="m el">${esc(t.title)}, ${esc(t.artist)}</p><div class="picks">${S.playlists.map(p => row(esc(p.name), "", sw("item", p.id + "|" + esc(id), has(p.tracks, id), esc(p.name)))).join("")}</div>` : ""}
    <form data-id="${esc(id)}"><input class="txt" name="name" maxlength="80" placeholder="Название нового плейлиста" aria-label="Название плейлиста" autocomplete="off"><button class="btn">Создать</button></form><div class="ft">${b("close", "", "chip tall", "Готово")}</div>`;
  if (!dlg().open) dlg().showModal();
  if (!id) $("input", dlg()).focus();
}

// ---------- действия
const saveHold = v => change({hold: v}).then(() => pick());
const refresh = () => api("GET", "fresh").then(r => { fresh = know(r.tracks); render(); }).catch(() => {});
async function mark(kind, t, on) {
  const l = kind === "like" ? "liked" : "banned", other = kind === "like" ? "banned" : "liked";
  S[l] = S[l].filter(x => x.id !== t.id); if (on) { S[l].unshift(t); S[other] = S[other].filter(x => x.id !== t.id); }
  await api(on ? "PUT" : "DELETE", `marks/${kind}/${encodeURIComponent(t.id)}`);
}
const ACT = {
  go(v) { view.v = v; view.full = false; view.sec = ""; rec = null; if (v === "find" && view.genre) { view.genre = ""; view.list = null; found.lists = []; } },
  pl(v) { view.v = "pl"; view.p = +v; }, tab(v) { view.tab = v; }, full() { view.full = !view.full; },
  genre(v) { view.genre = v; view.list = null; view.q = ""; found.tracks = null; found.lists = []; search(0); },
  toggle, next: () => forward(), prev: backward, play: v => start(T.get(v)),
  plplay(v) { const [p, n] = v.split(":").map(Number); return start(list(p).tracks[n], {c: {p, n}}); },
  wow() { ctx = null; return forward(); },
  like(v) { const t = v ? T.get(v) : cur?.track; if (t) return mark("like", t, !has(S.liked, t.id)); },
  async ban() { if (!cur) return; const t = cur.track; await mark("ban", t, true); toast(`«${t.title}» больше не включится`); await forward(); },
  unban: v => mark("ban", T.get(v), false),
  hold(v) { const h = cfg.hold; return saveHold(v === "auto" ? (h === null ? [] : null) : h?.includes(v) ? h.filter(k => k !== v) : [...(h || []), v]); },
  peek() { peek = !peek; }, other: () => pick(nxt ? [nxt.track.id] : []), repick: () => pick(),
  source(v) { const l = cfg.sources, n = l.includes(v) ? l.filter(x => x !== v) : [...l, v]; if (!n.length) return toast("Нужен хотя бы один источник"); return change({sources: n}).then(() => { refresh(); return pick(); }); },
  ytlist(v) { view.list = found.lists.find(p => p.id === v); found.tracks = null; search(0); },
  love(v) { const l = cfg.love; return change({love: l.includes(v) ? l.filter(x => x !== v) : [...l, v]}).then(() => pick()); },
  gen(v) { const l = cfg.off; return change({off: l.includes(v) ? l.filter(x => x !== v) : [...l, v]}).then(() => { refresh(); return pick(); }); },
  sec(v) { view.v = "set"; view.full = false; view.sec = v; rec = null; },
  cfg(v) { const i = v.indexOf(":"), k = v.slice(0, i), r = change({[k]: JSON.parse(v.slice(i + 1))}); if (k === "eq" && graph) wire(); return ["power", "rest"].includes(k) ? r.then(() => pick()) : r; },
  flip(k) { const r = change({[k]: !cfg[k]}); if (k === "open") peek = cfg.open; if (k === "level" && graph) wire(); return r; },
  sleep(v) { sleep = v; left = v * 60; },
  block: v => change({home: cfg.home.map(([k, on]) => [k, k === v ? !on : on])}),
  move(v) { const [i, d] = v.split(":").map(Number), h = cfg.home.map(x => [...x]); [h[i], h[i + d]] = [h[i + d], h[i]]; return change({home: h}); },
  rec(v) { rec = rec === v ? null : v; },
  add: v => choosePl(v), newpl: () => choosePl(""),
  async item(v) { const i = v.indexOf("|"), p = list(v.slice(0, i)), id = v.slice(i + 1), on = !has(p.tracks, id); await api(on ? "PUT" : "DELETE", `playlists/${p.id}/${encodeURIComponent(id)}`); p.tracks = on ? [...p.tracks, T.get(id)] : p.tracks.filter(t => t.id !== id); if (ctx?.p === p.id) ctx.n = p.tracks.findIndex(t => t.id === cur?.track.id); choosePl(id); },
  droppl(v) { const p = list(v); ask(`Удалить «${p.name}»?`, "Исчезнет только список. Сами песни и любимое останутся.", "Удалить", async () => { await api("DELETE", "playlists/" + p.id); S.playlists = S.playlists.filter(x => x !== p); if (ctx?.p === p.id) ctx = null; }); },
  wipe() { ask("Очистить историю?", "Offloop забудет, что играло и какие переходы тебе нравятся. Вернуть это нельзя. Любимое и плейлисты останутся.", "Очистить", async () => { await api("POST", "history/clear"); S.history = []; past = []; if (cur) cur.play = cur.play && null; await pick(); }); },
  reset() { ask("Вернуть обычные настройки?", "Вид, звук, клавиши и правила сюрпризов станут как после установки.", "Вернуть", async () => { cfg = S.settings = (await api("POST", "settings/reset")).settings; if (graph) wire(); els.forEach(loud); await pick(); }); },
  yes() { const f = dlg().then; dlg().close(); return f?.(); }, close() { dlg().close(); },
  save() { if (phone) return phone.save("offloop-settings.json", JSON.stringify(cfg, null, 2)); const l = document.createElement("a"); l.href = URL.createObjectURL(new Blob([JSON.stringify(cfg, null, 2)], {type: "application/json"})); l.download = "offloop-settings.json"; l.click(); setTimeout(() => URL.revokeObjectURL(l.href), 5000); },
  open() { $("#file").click(); }
};
async function act(name, v) {
  try { const r = ACT[name]?.(v); render(); await r; render(); } catch (e) { sayError(e); render(); }
}
document.addEventListener("click", e => { const x = e.target.closest("[data-a]"); if (x && x.dataset.a) act(x.dataset.a, x.dataset.v); });
document.addEventListener("submit", async e => {
  e.preventDefault(); const f = e.target, name = f.elements.name.value.trim(), id = f.dataset.id;
  if (!name) return f.elements.name.focus();
  try {
    const r = await api("POST", "playlists", {name}); S.playlists.push({id: r.id, name, tracks: []});
    if (id) await ACT.item(r.id + "|" + id); else { dlg().close(); view.v = "pl"; view.p = r.id; }
  } catch (x) { sayError(x); }
  render();
});
let volTimer;
document.addEventListener("input", e => {
  const t = e.target.dataset.t, v = +e.target.value;
  if (t === "seek") { e.target.held = true; tick(); }
  if (t === "vol") { cfg.vol = v; els.forEach(loud); tick(); clearTimeout(volTimer); volTimer = setTimeout(() => change({vol: cfg.vol}), 400); }
  if (t === "fade") { cfg.fade = v; tick(); clearTimeout(volTimer); volTimer = setTimeout(() => change({fade: cfg.fade}), 400); }
  if (t === "q") { view.q = e.target.value; view.genre = ""; view.list = null; found.lists = []; search(350); render(); }
});
document.addEventListener("change", async e => {
  if (e.target.dataset.t === "seek") { e.target.held = false; lastPos = +e.target.value; el().currentTime = lastPos; tick(); tellPhone(true); }
  if (e.target.id === "file" && e.target.files[0]) {
    try {
      const values = JSON.parse(await e.target.files[0].text()), r = await api("PATCH", "settings", values);
      cfg = S.settings = r.settings; if (graph) wire(); els.forEach(loud); toast(r.ignored.length ? "Настройки загружены, часть значений не подошла" : "Настройки загружены"); pick();
    } catch (x) { toast(x instanceof ApiError ? x.message : "Это не файл настроек Offloop"); }
    e.target.value = ""; render();
  }
});
document.addEventListener("keydown", e => {
  if (dlg().open || e.ctrlKey || e.altKey || e.metaKey || !S) return;
  if (rec) {
    if (e.code === "Tab") return; e.preventDefault();
    if (e.code !== "Escape" && /^[a-z0-9]+$/i.test(e.code)) {
      const keys = {...cfg.keys}, other = Object.keys(keys).find(k => keys[k] === e.code); if (other) keys[other] = keys[rec]; keys[rec] = e.code; change({keys});
    }
    rec = null; return render();
  }
  if (e.code === "Escape" && view.full) { view.full = false; return render(); }
  if (e.repeat || e.target.matches("input") || (e.target.matches("button,a") && /Space|Enter/.test(e.code))) return;
  const k = Object.keys(cfg.keys).find(k => cfg.keys[k] === e.code);
  if (k) { e.preventDefault(); act(k, ""); }
});
setInterval(() => {
  // звук завис без ошибки: ждём 20 секунд и открываем песню заново
  const pos = el().currentTime;
  if (playing && cur && el().track && pos === stuckAt) { if (++stuckFor >= 20) broken("завис"); } else stuckFor = 0;
  stuckAt = pos;
  // связи не было: пробуем сами через 5, 10, 20 и дальше каждые 30 секунд
  if (nxt) retryStep = 5;
  if (pickError?.name === "offline" && !picking) {
    if (++retryIn >= retryStep) { retryIn = 0; retryStep = Math.min(30, retryStep * 2); pick().then(() => { if (nxt && !fresh.length) refresh(); }); }
  } else retryIn = 0;
  if (playing && left && !--left) { sleep = "0"; const e = el(); ramp(e, 0, 4, () => { pause(); e.gain = 1; loud(e); render(); toast("Таймер сна остановил музыку"); }); }
}, 1000);
addEventListener("pagehide", finish);
small.addEventListener("change", render); light.addEventListener("change", render);

(async () => {
  try {
    await load(); view.v = cfg.first;
    if (S.history[0]) cur = {track: S.history[0], heard: 0, play: null};
    render(); media();
    await pick(); refresh();
  } catch (e) { $("#app").innerHTML = `<p class="empty" style="padding:40px">${esc(e.message)}</p>`; }
})();
