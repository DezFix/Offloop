"""Сервер Offloop: отдаёт интерфейс и REST API. Слушает только этот компьютер."""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import requests
import segno
from flask import Flask, Response, jsonify, request, send_from_directory

from . import __version__, ailist, backup, finds, links
from .core import LEARN_FIRST, VERSION, Choice, Track, anchors, choose_next, experiment_share, learn, listener, mix, shelf
from .db import TRACK_FIELDS, Store
from .engine import Engine
from .google import Google, Trouble
from .holidays import choose as choose_festive, current, started
from .info import Info
from .settings import clean, defaults
from .swap import Swap
from .tray import clean_menu
from .update import Updater
from .window import ACTIONS, Desktop
from .youtube import GENRES, HOLIDAY, STYLES, THEMES, WORLDS, Gone, Offline, YouTube

log = logging.getLogger("offloop")
LOCAL = {"127.0.0.1", "localhost"}
HIDDEN = ("ukrainian",)  # местные разделы, которых не должно быть среди жанров
FRESH = {"rare": 365, "new": 45}  # сколько дней находка считается открытием
MIX = 30  # песен в миксе на тему
WEEK = 30  # песен в подборке недели
FEW = 6  # открытий осталось мало: пора искать ещё
ENOUGH = 40  # столько песен хватает для хорошего выбора
REASONS = ("near", "try", "holiday", *WORLDS, *finds.KINDS)  # почему выбрана песня. С "holiday" песня не влияет на вкус


def error(code: int, name: str, text: str):
    return jsonify(error=name, text=text), code


def create_app(store: Store, youtube: YouTube | None = None, info: Info | None = None, google: Google | None = None, background: bool = True, today=date.today,
               updater: Updater | None = None, desktop=None, web_http=requests) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    folder = Path(store.path).parent
    youtube, info = youtube or YouTube(engine=Engine(folder, allowed=lambda: settings()["updates"])), info or Info()
    google = google or Google(store)
    updater, desktop = updater or Updater(folder), desktop or Desktop()
    swap = Swap(store, changed=lambda: google.poke())
    bringing = {"busy": False}  # перенос плейлиста из другого сервиса: что сделано
    web = Path(__file__).parent / "web"
    filling, guard, festive_guard, weekly = threading.Lock(), threading.Lock(), threading.Lock(), threading.Lock()
    exploring: dict[str, threading.Lock] = {}
    digging = {kind: threading.Lock() for kind in finds.KINDS}

    def settings() -> dict:
        return defaults() | clean(store.settings())

    desktop.where = lambda: settings()["tray"]

    # ---------- запас песен
    def fetch(genres: list[str]) -> None:
        """Набрать песен нескольких жанров сразу. Offline: не ответил ни один."""

        def one(genre):
            try:
                return youtube.songs_of(genre)
            except Offline as e:
                return e

        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(one, genres))
        good = [a for a in answers if not isinstance(a, Offline)]
        if not good and answers:
            raise answers[0]
        store.save_tracks([t for a in good for t in a])

    def explore(track_id: str) -> None:
        """Найти похожие песни, если их ещё не искали или почти все уже звучали."""
        with guard:
            busy = exploring.setdefault(track_id, threading.Lock())
        with busy:  # запасной поток и выбор песни не должны искать одно и то же
            known = store.links([track_id]).get(track_id, {})
            if len(known.keys() - store.heard()) >= ENOUGH // 2:
                return
            found = youtube.explore(track_id.removeprefix("yt:"))
            store.save_tracks([t for t, _ in found.values()])
            store.save_near(track_id, {i: rank for i, (_, rank) in found.items()})

    def explore_all(ids: list[str]) -> Offline | None:
        """Возвращает ошибку, если хоть одна песня осталась без похожих."""

        def one(track_id):
            try:
                explore(track_id)
            except Offline as e:
                return e
            finally:
                store.close()

        with ThreadPoolExecutor(3) as pool:
            return next(filter(None, list(pool.map(one, ids))), None)

    def nearest(links: dict[str, dict[str, int]], omit: set[str], count: int, artist: str = "") -> list[tuple[dict, str]]:
        """Самые похожие песни и на какую похожи. Сначала похожие сразу на несколько, по одной от артиста."""
        score, best = {}, {}
        for seed, ranks in links.items():
            for i, rank in ranks.items():
                if i not in omit:
                    score[i] = score.get(i, 0) + 1 / (10 + rank)
                    if i not in best or rank < links[best[i]][i]:
                        best[i] = seed
        found, artists = [], {artist}
        for t in store.playable(sorted(score, key=score.get, reverse=True)[:300], auto=True):
            if len(found) < count and t["artist"] not in artists and not VERSION.search(t["title"]):
                artists.add(t["artist"])
                found.append((t, best[t["id"]]))
        return found

    def facts(track: dict) -> dict:
        """Альбом, год и жанр. Жанр запоминаем: по нему приложение учится."""
        known = store.info(track["id"], "facts")
        if known is None:
            known = info.facts(track)
            store.save_info(track["id"], "facts", known)
            if known.get("genre"):
                store.set_genre(track["id"], known["genre"])
        return known

    def later(work) -> None:
        """Выполнить в запасном потоке, не больше одного за раз."""
        if not background or not filling.acquire(blocking=False):
            return

        def run():
            try:
                work()
            except (Offline, Gone) as e:
                log.info("Запас не пополнен: %s", e)
            finally:
                store.close()
                filling.release()

        threading.Thread(target=run, daemon=True).start()

    def learn_ai() -> None:
        """Раз в неделю обновить список артистов, чью музыку делает ИИ."""
        if settings()["noai"] and store.info("ai", "list", ailist.DAYS) is None and store.info("ai", "asked", 1 / 4) is None:
            store.save_info("ai", "asked", {"at": time.time()})  # не ответили: снова не раньше чем через шесть часов
            if found := ailist.fetch(web_http):
                store.save_ai(found)

    def sync_google(force: bool = False) -> None:
        """Сверка в своём потоке: общий запасной бывает занят поиском песен, и просьба пропала бы."""
        if not background:
            return google.sync(force)
        if google.busy and not force:
            return

        def run():
            try:
                google.sync(force)
            finally:
                store.close()

        threading.Thread(target=run, daemon=True).start()

    def fill(track: dict, festive: bool) -> None:
        """Пока играет песня: похожие, сведения о ней и свежий запас для экспериментов."""
        if not festive:  # похожие на праздничную тоже праздничные: в обычном запасе они не нужны
            explore(track["id"])
        try:
            facts(track)
        except Offline as e:
            log.info("Сведений о песне нет: %s", e)
        s = settings()
        genres = [g for g in GENRES if g not in s["off"]]
        if genres:
            genre = random.choice(genres)
            tired = store.heard()
            if sum(t.genre == genre and t.id not in tired for t in store.pool(s["off"])) < ENOUGH * 4:
                fetch([genre])

    def local_styles() -> dict[str, str]:
        return {n: g for n, g in youtube.local_styles().items() if not n.lower().startswith(HIDDEN)}

    def holiday() -> str | None:
        return current(today()) if settings()["holidays"] else None

    def stock_up(name: str, lang: str) -> None:
        """Набрать песен праздника, если их ещё нет. Список живёт 30 дней."""
        with festive_guard:
            if store.info("holiday:" + name, lang) is None:
                found = youtube.holiday(name, lang)
                store.save_holiday(name, found)
                store.save_info("holiday:" + name, lang, {"songs": len(found)} if found else {})

    def pick_festive(name: str, lang: str, skip: frozenset[str]) -> Choice | None:
        try:
            stock_up(name, lang)
        except Offline:
            if not store.holiday(name):
                raise
        track = choose_festive(store.holiday(name), store.heard_since(started(name, today())), skip)
        return Choice(track, ("holiday",)) if track else None

    def pick_world(name: str, lang: str, skip: frozenset[str]) -> Choice | None:
        """Музыка из игр или из кино. Повторы начнутся, только когда прозвучит всё."""
        try:
            stock_up(name, lang)
        except Offline:
            if not store.holiday(name):
                raise
        track = choose_festive(store.holiday(name), store.heard_since(0), skip)
        return Choice(track, ("holiday", name)) if track else None

    # ---------- открытия: малоизвестное и новинки
    def many(work, items) -> list:
        """Выполнить для всех сразу. Offline: не ответил никто."""

        def one(x):
            try:
                return work(x)
            except Offline as e:
                return e
            finally:
                store.close()

        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(one, items))
        good = [a for a in answers if not isinstance(a, Offline)]
        if answers and not good:
            raise answers[0]
        return good

    def known_brief(artist: str, days: float = 30) -> dict:
        known = store.info(artist, "brief", days)
        if known is None:
            known = youtube.brief(artist)
            store.save_info(artist, "brief", known)
        return known

    def dig(kind: str) -> None:
        """Пополнить запас открытий, если он кончается, а новинки ещё и раз в два дня."""
        with digging[kind]:
            s = settings()
            history = store.for_algorithm(s["love"])
            rest = len(finds.left(store.finds(kind, FRESH[kind], s["off"]), history))
            if rest >= FEW and (kind == "rare" or store.info(kind, "dig", 2)):
                return
            if rest and store.info(kind, "dig", 1 / 24):  # искали только что: больше пока не найти
                return

            def brief(artist):
                return known_brief(artist, 2 if kind == "new" else 30)

            loved = {a: v for a, v in learn(history, {}).artist.items() if v > 0 and a.startswith("yt:")}
            seeds = sorted(loved, key=loved.get, reverse=True)[:20]
            if len(seeds) < 3:  # вкус ещё неизвестен: начинаем с выбранных жанров
                genres = [g for g in GENRES if g not in s["off"]]
                genres = [g for g in genres if g in s["love"]] or genres
                if not any(t.genre in genres for t in store.pool(s["off"])):
                    fetch(genres)
                seeds += sorted({t.artist_id for t in store.pool(s["off"]) if t.genre in genres and t.artist_id} - {*seeds})
            seeds = random.sample(seeds, min(6, len(seeds)))
            if kind == "rare":
                found = finds.rare(seeds, set(history.artists), brief, youtube.songs, many)
            else:
                day = today()  # в январе новинок этого года ещё почти нет
                festive = HOLIDAY["newyear"][1]
                found = finds.new(seeds, {day.year, day.year - (day.month == 1)}, brief, youtube.release, youtube.latest, many, festive.search)
            store.save_finds(kind, found)
            store.save_info(kind, "dig", {"found": len(found)})

    def pick_find(kind: str, skip: frozenset[str]) -> Choice | None:
        s = settings()
        history = store.for_algorithm(s["love"])
        if not finds.left(store.finds(kind, FRESH[kind], s["off"]), history, skip):
            dig(kind)
        taste = learn(history, store.links([t.id for t, _, _ in history.rated]))
        track = finds.choose(store.finds(kind, FRESH[kind], s["off"]), history, taste, skip)
        later(lambda: dig(kind))
        return Choice(track, (kind,)) if track else None

    def pick_any(last: str | None, skip: frozenset[str]) -> Choice | None:
        """Малоизвестное и новинки по очереди. Если одно кончилось или не ответило, играет другое."""
        kinds = sorted(finds.KINDS, key=lambda k: (k == last, random.random()))
        failed = None
        for kind in kinds:
            try:
                if choice := pick_find(kind, skip):
                    return choice
            except Offline as e:
                failed = failed or e
        if failed:
            raise failed
        return None

    def warm(ids: list[str]) -> None:
        """Узнать адрес звука заранее, чтобы песня началась сразу."""
        if not background:
            return

        def run():
            for track_id in ids:
                try:
                    youtube.sound(track_id)
                except (Offline, Gone) as e:
                    log.info("Звук заранее не открылся: %s", e)

        threading.Thread(target=run, daemon=True).start()

    def pick(now: Track | None, skip: frozenset[str], surprise: bool | None) -> tuple[Choice | None, Choice | None]:
        """Следующая песня и запасная: на случай, если текущую пропустят."""
        s = settings()
        history, favourites = store.for_algorithm(s["love"]), store.favourites(3)
        around, instead = anchors(history, favourites), anchors(history, favourites, skipped=True)
        if now and now.id not in around:
            around = {now.id: 1.0} | {i: w * 0.5 for i, w in around.items()}
        offline = explore_all([i for i, w in around.items() if w > 0][:4])
        pool = store.pool(s["off"])
        genres = [g for g in GENRES if g not in s["off"]]
        if len(pool) < ENOUGH and genres:
            try:
                fetch([g for g in genres if g in s["love"]] or genres)
            except Offline:
                if not pool:
                    raise
            pool = store.pool(s["off"])
        links = store.links([*around, *instead, *(t.id for t, _, _ in history.rated)])

        def choose(seeds, omit, wish):
            return choose_next(pool, history, links, seeds, s["power"], s["rest"], omit, wish)

        choice = choose(around, skip, surprise)
        if choice is None:
            if offline:
                raise offline
            if genres:
                fetch(genres)
                pool = store.pool(s["off"])
                choice = choose(around, skip, surprise)
        spare = choose(instead, skip | {choice.track.id}, False) if choice else None
        return choice, spare

    # ---------- защита: другие сайты в браузере не должны управлять плеером
    @app.before_request
    def only_local():
        host = urlsplit("//" + request.host).hostname
        origin = request.headers.get("Origin")
        if host not in LOCAL or (origin and origin != request.host_url.rstrip("/")):
            return error(403, "forbidden", "Запрос не от Offloop")
        if request.method not in ("GET", "HEAD") and request.headers.get("X-Offloop") != "1":
            return error(403, "forbidden", "Запрос не от Offloop")

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: https:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.errorhandler(Offline)
    def offline(e):
        log.warning("Нет ответа: %s", e)
        return error(503, "offline", "Музыка не отвечает. Проверь интернет или попробуй позже")

    @app.errorhandler(Gone)
    def gone(e):
        log.warning("Песня недоступна: %s", e)
        return error(404, "gone", "Эта песня недоступна")

    # ---------- страницы
    @app.get("/")
    def index():
        page = (web / "index.html").read_text(encoding="utf-8")
        return Response(page.replace('data-lang="auto"', f'data-lang="{settings()["lang"]}"'), mimetype="text/html")

    @app.get("/web/<path:name>")
    def files(name):
        return send_from_directory(web, name, max_age=0)

    # ---------- состояние
    @app.get("/api/state")
    def state():
        return jsonify(
            version=__version__,
            holiday=holiday(),
            days=store.days(),
            settings=settings(),
            genres=list(GENRES),
            liked=store.marked("like"),
            banned=store.marked("ban"),
            barred=store.banned_artists(),
            history=store.history(),
            playlists=store.playlists(),
            resume=store.resumes(),
            spot=store.spot(),
        )

    @app.put("/api/spot")
    def spot():
        """Запомнить место в песне: после паузы телефон может выгрузить приложение."""
        body = request.get_json()
        at = body.get("at")
        if not store.track(body.get("id")) or not isinstance(at, (int, float)) or not 0 <= at < 86400:
            return error(404, "no_track", "Такой песни нет")
        store.save_spot(body["id"], at)
        return jsonify(ok=True)

    @app.put("/api/resume")
    def resume():
        """Запомнить место в списке, чтобы продолжить потом."""
        body = request.get_json()
        key, at, tracks = str(body.get("id") or ""), body.get("at"), body.get("tracks") or []
        if not re.fullmatch(r"[\w-]{1,120}", key) or not isinstance(tracks, list) or len(tracks) > 1000:
            return error(400, "bad_list", "Такой список не запомнить")
        value = {"name": str(body.get("name") or "")[:200], "kind": str(body.get("kind") or "")[:20], "at": str(at), "tracks": [str(t) for t in tracks]}
        store.save_resume(key, value if at else None)
        return jsonify(ok=True)

    @app.get("/api/fresh")
    def fresh():
        """Несколько песен, которых ещё не было, для главной."""
        s = settings()
        history, seeds = store.for_algorithm(s["love"]), store.favourites(6)
        name, lang = holiday(), "en" if request.args.get("lang") == "en" else "ru"

        def ahead():
            explore_all(seeds)
            if name:  # чтобы праздник начался сразу после нажатия
                stock_up(name, lang)
            for kind in finds.KINDS if store.heard() else ():  # на первом запуске важнее первая песня
                dig(kind)
            for world in WORLDS if store.heard() else ():
                stock_up(world, lang)
            learn_ai()

        later(ahead)
        links = store.links([t.id for t, _, _ in history.rated])
        found = shelf(store.pool(s["off"]), history, links, 0, 12)  # 0: только то, чего ещё не было, даже если сюрпризам можно повторяться
        near = {}  # на что похожа: где она стоит ближе всего
        for seed, ranks in links.items():
            for i, rank in ranks.items():
                if i not in near or rank < near[i][0]:
                    near[i] = rank, seed
        names = {t.id: t.title for t, _, _ in history.rated}
        return jsonify(tracks=[store.track(t.id) | {"to": names.get(near[t.id][1]) if t.id in near else None} for t in found])

    @app.get("/api/week")
    def week():
        """Подборка недели: новые песни под вкус, с понедельника до понедельника одни и те же."""
        monday = today() - timedelta(days=today().weekday())
        with weekly:  # две вкладки не должны собрать две разные подборки
            saved = store.info("app", "week", 3650)
            if not saved or saved["day"] != monday.isoformat():
                s = settings()
                history = store.for_algorithm(s["love"])
                old = saved["old"] + saved["tracks"] if saved else []  # прошлые недели не повторяются, даже если их не слушали
                chosen = []
                if len(history.rated) >= LEARN_FIRST:  # раньше вкус ещё не известен, а список на всю неделю
                    def choose():
                        return shelf([t for t in store.pool(s["off"]) if t.id not in old], history, store.links([t.id for t, _, _ in history.rated]), 0, WEEK)

                    explore_all(store.favourites(8))  # список на всю неделю: сначала находим похожее на любимое. Нет сети: берём из запаса
                    chosen, genres = choose(), [g for g in GENRES if g not in s["off"]]
                    if len(chosen) < WEEK and genres:
                        try:
                            fetch([g for g in genres if g in s["love"]] or genres)
                            chosen = choose()
                        except Offline:
                            chosen = []  # соберём, когда появится связь
                if not chosen:
                    return jsonify(day=monday.isoformat(), tracks=[], heard=[])
                saved = {"day": monday.isoformat(), "tracks": [t.id for t in chosen], "old": old[-WEEK * 8 :]}
                store.save_info("app", "week", saved)
        tracks = store.playable(saved["tracks"], auto=True)
        return jsonify(day=saved["day"], tracks=tracks, heard=sorted({t["id"] for t in tracks} & store.heard()))

    @app.get("/api/taste")
    def taste():
        """Чему приложение научилось: видно в настройках."""
        s = settings()
        history, about = store.for_algorithm(s["love"]), store.portrait()
        known = learn(history, {})
        names = {t.who: t.artist for t, _, _ in history.rated}
        artists = sorted((a for a, v in known.artist.items() if v > 0.3), key=known.artist.get, reverse=True)
        return jsonify(
            kind=listener(history, about["tries"]), heard=about["heard"], decade=about["decade"], tries=about["tries"],
            finished=round(100 * sum(v > 0 for _, v, _ in history.rated) / max(1, len(history.rated))),
            share=round(experiment_share(history, s["power"]), 3), need=LEARN_FIRST,
            genres=sorted(([g, round(known.of_genre(g), 2)] for g in known.genre), key=lambda x: -x[1]),
            artists=[names[a] for a in artists[:12]],
            rated=len(history.rated),
        )

    # ---------- музыка
    @app.post("/api/next")
    def next_track():
        body = request.get_json()
        wish = body.get("surprise")
        now = store.core_track(body.get("now"))
        skip, name = frozenset(map(str, body.get("skip") or [])), holiday()
        choice = spare = None
        if name and body.get("holiday") == name:  # праздник мог закончиться, пока приложение открыто
            choice, spare = pick_festive(name, "en" if body.get("lang") == "en" else "ru", skip), None
        elif body.get("find") in WORLDS:
            choice, spare = pick_world(body["find"], "en" if body.get("lang") == "en" else "ru", skip), None
        elif body.get("find") == "any":
            choice, spare = pick_any(body.get("last"), skip), None
        elif body.get("find") in finds.KINDS:
            choice, spare = pick_find(body["find"], skip), None
        if not choice:  # обычный подбор, а ещё если праздник или открытия закончились
            if now and store.seasonal(now.id):
                now = None
            choice, spare = pick(now, skip, wish if isinstance(wish, bool) else None)
        if not choice:
            return error(404, "empty", "Нечего предложить")
        warm([c.track.id for c in (choice, spare) if c])

        def public(c: Choice) -> dict:
            to = store.track(c.to) if c.to else None
            return {"track": store.track(c.track.id), "by": c.by, "to": to and to["title"], "fans": store.fans(c.track.id) if "rare" in c.by else 0}

        return jsonify(**public(choice), alt=public(spare) if spare else None)

    @app.get("/api/search")
    def search():
        genre, text = request.args.get("genre"), request.args.get("q", "").strip()
        playlist = request.args.get("list", "")
        genre = genre if genre in GENRES else None
        style, sections, local = request.args.get("style", ""), None, None
        if style in STYLES:
            sections, genre = STYLES[style]
        elif style.startswith("local:"):  # раздел страны слушателя
            local = local_styles().get(style[6:])
            if local:
                sections, genre = (style[6:],), local
        tracks, lists = [], []
        if re.fullmatch(r"[\w-]{10,80}", playlist):
            tracks = youtube.playlist(playlist, genre)
        elif sections or genre:
            lists = youtube.lists(sections) if sections else youtube.genre_lists(genre)

            def one(p):
                try:
                    return youtube.playlist(p["id"], genre)
                except Offline:
                    return []

            with ThreadPoolExecutor(3) as pool:
                parts = list(pool.map(one, lists[:3]))
            # по очереди из каждого плейлиста
            tracks = [p[n] for n in range(max(map(len, parts), default=0)) for p in parts if n < len(p)]
        elif text:
            tracks = youtube.search(text[:200])
        tracks = list({t["id"]: t for t in tracks}.values())
        store.save_tracks(tracks)
        banned = {t["id"] for t in store.marked("ban")}
        tracks = [t for t in tracks if t["id"] not in banned][:100]
        heard = store.heard()
        return jsonify(tracks=tracks, lists=lists[:9], heard=[t["id"] for t in tracks if t["id"] in heard])

    @app.get("/api/styles")
    def styles():
        """Жанры страны слушателя: их знает только YouTube Music."""
        return jsonify(local=list(local_styles()))

    @app.get("/api/library")
    def library():
        opened = store.mixes()
        return jsonify(mixes=sorted(THEMES, key=lambda t: -opened.get(t, 0)), artists=store.top_artists(12))

    @app.post("/api/mix/<theme>")
    def themed(theme):
        """Микс на тему: новый каждый день или по просьбе."""
        if theme not in THEMES:
            return error(404, "no_theme", "Такой темы нет")
        again, day = bool(request.get_json().get("again")), today().isoformat()
        saved = store.mix(theme)
        if not saved or saved["day"] != day or again:
            try:
                found = youtube.themed(theme)
                store.save_tracks(found)
                s = settings()
                history = store.for_algorithm(s["love"])
                pool = [store.core_track(t["id"]) for t in store.playable([t["id"] for t in found], auto=True)]
                chosen = mix([t for t in pool if t.genre not in s["off"]], history, store.links([t.id for t, _, _ in history.rated]), s["rest"], MIX)
            except Offline:
                if not saved or again:
                    raise
            else:
                if chosen or not saved:
                    saved = {"day": day, "tracks": [t.id for t in chosen], "opened": saved["opened"] if saved else 0}
        store.save_info(theme, "mix", saved | {"opened": saved["opened"] + (not again)})
        return jsonify(tracks=store.playable(saved["tracks"], auto=True))

    # ---------- сведения
    @app.get("/api/tracks/<track_id>/facts")
    def track_facts(track_id):
        track = store.track(track_id)
        return jsonify(facts(track)) if track else error(404, "no_track", "Такой песни нет")

    @app.get("/api/tracks/<track_id>/loudness")
    def track_loudness(track_id):
        if not store.track(track_id):
            return error(404, "no_track", "Такой песни нет")
        known = store.info(track_id, "loudness")
        if known is None:
            value = youtube.loudness(track_id)
            known = {} if value is None else {"lufs": value}
            store.save_info(track_id, "loudness", known)
        return jsonify(known)

    @app.get("/api/tracks/<track_id>/lyrics")
    def track_lyrics(track_id):
        track = store.track(track_id)
        if not track:
            return error(404, "no_track", "Такой песни нет")
        known = store.info(track_id, "lyrics")
        if known is None:
            known = info.lyrics(track)
            store.save_info(track_id, "lyrics", known)
        return jsonify(known)

    @app.get("/api/tracks/<track_id>/card")
    def track_card(track_id):
        """Своё о песне: сколько раз слушали и что на неё похоже."""
        if not store.track(track_id):
            return error(404, "no_track", "Такой песни нет")
        return jsonify(store.listened(track_id))

    @app.get("/api/tracks/<track_id>/similar")
    def track_similar(track_id):
        track = store.track(track_id)
        if not track:
            return error(404, "no_track", "Такой песни нет")
        problem = explore_all([track_id])
        near = store.links([track_id]).get(track_id, {})
        if problem and not near:
            raise problem
        found = nearest({track_id: near}, {track_id}, 12, track["artist"])
        return jsonify(tracks=[t for t, _ in found])

    @app.get("/api/artists/<artist_id>")
    def artist(artist_id):
        if not re.fullmatch(r"yt:[\w-]{10,60}", artist_id):
            return error(404, "no_artist", "Такого артиста нет")
        lang = "en" if request.args.get("lang") == "en" else "ru"
        kind = "artist" if lang == "ru" else "artist-en"
        known = store.info(artist_id, kind, 3)  # чаще, чем остальное: у артиста выходят новые песни
        if known is None or "releases" not in known:
            old = store.info(artist_id, kind, 3650)
            try:
                known = youtube.artist(artist_id, lang)
            except Offline:
                if not old:
                    raise
                known = {"releases": []} | old
            else:
                store.save_tracks(known["tracks"])
                store.save_info(artist_id, kind, known)
        return jsonify(known | {"heard": store.heard_of(artist_id)})

    @app.get("/api/artists/<artist_id>/similar")
    def artist_similar(artist_id):
        """Песни похожих артистов по кругу, сначала те, что ещё не играли."""
        if not re.fullmatch(r"yt:[\w-]{10,60}", artist_id):
            return error(404, "no_artist", "Такого артиста нет")
        near = [x["id"] for x in known_brief(artist_id)["near"]]
        near = random.sample(near, min(8, len(near)))

        def songs(who):
            known = known_brief(who)["songs"]
            return youtube.songs(known) if known else []

        found = [[t for t in part if not VERSION.search(t["title"])] for part in many(songs, near)]
        store.save_tracks([{k: t[k] for k in TRACK_FIELDS} for part in found for t in part])
        heard = store.heard()
        for part in found:
            random.shuffle(part)
            part.sort(key=lambda t: t["id"] in heard)
        chosen = [part[n]["id"] for n in range(4) for part in found if n < len(part)]
        return jsonify(tracks=store.playable(list(dict.fromkeys(chosen)), auto=True))

    @app.route("/api/artists/<artist_id>/ban", methods=["PUT", "DELETE"])
    def artist_ban(artist_id):
        """Не включать артиста самому. Найти его и включить вручную можно и дальше."""
        if not re.fullmatch(r"yt:[\w-]{10,60}", artist_id):
            return error(404, "no_artist", "Такого артиста нет")
        known = store.info(artist_id, "artist", 3650) or store.info(artist_id, "artist-en", 3650) or {}
        store.ban_artist(artist_id, known.get("name") or store.name_of(artist_id), request.method == "PUT")
        return jsonify(barred=store.banned_artists())

    @app.get("/api/albums/<album_id>")
    def album(album_id):
        if not re.fullmatch(r"MPREb_[\w-]{5,40}", album_id):
            return error(404, "no_album", "Такого альбома нет")
        known = store.info(album_id, "album")
        if known is None:
            known = youtube.album(album_id)
            store.save_tracks(known["tracks"])
            store.save_info(album_id, "album", known)
        return jsonify(known)

    @app.get("/api/stream/<track_id>")
    def stream(track_id):
        if not store.track(track_id):
            return error(404, "no_track", "Такой песни нет")
        # звук идёт через нас: напрямую браузер не даст его обработать
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("Range", ""))
        start, end = (int(asked[1]), int(asked[2]) if asked[2] else None) if asked else (0, None)
        try:
            first, size, mime = youtube.chunk(track_id, start, end)
        except ValueError:
            return error(416, "range", "Песня короче")
        last = size - 1 if end is None else min(end, size - 1)

        def body():
            data, at = first, start
            while True:
                yield data
                at += len(data)
                if at > last:
                    return
                data = youtube.chunk(track_id, at, last)[0]

        response = Response(body(), 206 if asked else 200, mimetype=mime)
        response.headers["Accept-Ranges"] = "bytes"
        response.headers["Content-Length"] = str(last - start + 1)
        if asked:
            response.headers["Content-Range"] = f"bytes {start}-{last}/{size}"
        return response

    @app.post("/api/tracks/<track_id>/check")
    def check(track_id):
        """Песня не заиграла: виновата она или связь?"""
        works = youtube.works(track_id)
        if not works:
            store.set_broken(track_id)
        return jsonify(works=works)

    @app.post("/api/plays")
    def play():
        body = request.get_json()
        now = store.track(body.get("track"))
        if not now:
            return error(404, "no_track", "Такой песни нет")
        by = [r for r in REASONS if r in (body.get("by") or [])]
        play_id = store.add_play(now["id"], body.get("prev"), by, bool(body.get("jump")))
        festive = "holiday" in by or store.seasonal(now["id"])
        later(lambda: fill(now, festive))
        return jsonify(id=play_id)

    @app.post("/api/plays/<int:play_id>/end")
    def end(play_id):
        store.end_play(play_id, float(request.get_json().get("heard") or 0))
        return jsonify(ok=True)

    @app.route("/api/marks/<kind>/<track_id>", methods=["PUT", "DELETE"])
    def mark(kind, track_id):
        if kind not in ("like", "ban") or not store.track(track_id):
            return error(404, "no_track", "Такой песни нет")
        on = request.method == "PUT"
        store.set_mark(track_id, kind, on)
        google.poke()
        if on:
            store.rate_last_play(track_id, 1 if kind == "like" else -1)
        return jsonify(ok=True)

    @app.post("/api/history/clear")
    def clear():
        store.clear_history()
        return jsonify(ok=True)

    # ---------- плейлисты
    @app.post("/api/playlists")
    def add_playlist():
        body = request.get_json()
        name, tracks = str(body.get("name") or "").strip()[:80], body.get("tracks") or []
        if not name:
            return error(400, "no_name", "Нужно название")
        playlist = store.add_playlist(name)
        for t in store.playable(list(map(str, tracks))[:200]):
            store.set_item(playlist, t["id"], True)
        google.poke()
        return jsonify(id=playlist)

    @app.patch("/api/playlists/<int:playlist>")
    def rename_playlist(playlist):
        name = str(request.get_json().get("name") or "").strip()[:80]
        if not name:
            return error(400, "no_name", "Нужно название")
        store.rename_playlist(playlist, name)
        google.poke()
        return jsonify(name=name)

    @app.get("/api/playlists/<int:playlist>/about")
    def playlist_about(playlist):
        return jsonify(albums=store.albums(playlist), google=store.in_google(playlist))

    @app.get("/api/playlists/<int:playlist>/similar")
    def playlist_similar(playlist):
        """Что подойдёт в плейлист: похожее на несколько случайных песен из него."""
        inside = {t["id"]: t for p in store.playlists() if p["id"] == playlist for t in p["tracks"]}
        seeds = random.sample(list(inside), min(4, len(inside)))
        problem = explore_all(seeds)
        links = store.links(seeds)
        if problem and not links:
            raise problem
        return jsonify(tracks=[t | {"to": inside[seed]["title"]} for t, seed in nearest(links, set(inside), 6)])

    @app.delete("/api/playlists/<int:playlist>")
    def drop_playlist(playlist):
        store.drop_playlist(playlist)
        google.poke()
        return jsonify(ok=True)

    @app.route("/api/playlists/<int:playlist>/<track_id>", methods=["PUT", "DELETE"])
    def item(playlist, track_id):
        if not store.track(track_id) or playlist not in {p["id"] for p in store.playlists()}:
            return error(404, "not_found", "Нет такой песни или плейлиста")
        store.set_item(playlist, track_id, request.method == "PUT")
        google.poke()
        return jsonify(ok=True)

    # ---------- плейлист из другого сервиса
    @app.get("/api/import")
    def import_state():
        return jsonify(dict(bringing))

    @app.post("/api/import")
    def import_start():
        body = request.get_json()
        source = links.parse(str(body.get("url") or "")[:2000])
        if not source:
            raise Trouble("Не узнаю ссылку. Подойдёт плейлист или альбом из Spotify, Apple Music, Deezer или YouTube Music")
        with guard:
            if bringing["busy"]:
                raise Trouble("Уже переношу другой плейлист. Подожди немного")
            bringing.clear()
            bringing.update(busy=True, name="", done=0, total=0, missed=[], playlist=None, cut=False, error="")
        taste = bool(body.get("taste", True))

        def run():
            try:
                bring(source, taste)
            except links.Unknown as e:
                log.info("Плейлист не открылся: %s", e)
                bringing["error"] = "Плейлист не открылся. Проверь, что он доступен всем по ссылке"
            except (Offline, requests.RequestException) as e:
                log.info("Плейлист не перенесён: %s", e)
                bringing["error"] = "Музыка не отвечает. Проверь интернет или попробуй позже"
            except Exception:
                log.exception("Сбой переноса")
                bringing["error"] = "Что-то пошло не так"
            finally:
                bringing["busy"] = False
                store.close()

        if background:
            threading.Thread(target=run, daemon=True).start()
        else:
            run()
        return jsonify(dict(bringing))

    def bring(source: tuple[str, str, str], taste: bool) -> None:
        if source[0] == "youtube":
            name, found, total = youtube.whole(source[2])
            if not found:
                raise links.Unknown("пусто")
            bringing.update(name=name, done=total, total=total, cut=False)
        else:
            name, songs = links.fetch(*source, http=web_http)
            bringing.update(name=name, total=len(songs), cut=source[0] in ("spotify", "apple") and len(songs) == links.FIRST)

            def one(song):
                title, artist, seconds = song
                try:
                    return links.best(title, artist, seconds, youtube.search(f"{artist} {title}"))
                except Offline as e:
                    return e
                finally:
                    bringing["done"] += 1

            with ThreadPoolExecutor(4) as pool:
                answers = list(pool.map(one, songs))
            if all(isinstance(a, Offline) for a in answers):
                raise answers[0]
            bringing["missed"] = [f"{artist} - {title}" for (title, artist, _), a in zip(songs, answers) if not isinstance(a, dict)]
            found = list({a["id"]: a for a in answers if isinstance(a, dict)}.values())
            if not found:
                raise links.Unknown("ни одной песни не нашлось")
        store.save_tracks(found)
        playlist, now = store.add_playlist(name.strip()[:80] or "Offloop", taste=int(taste)), time.time()
        for n, t in enumerate(found):
            store.set_item(playlist, t["id"], True, now + n / 1000)
        bringing["playlist"] = playlist
        google.poke()

    # ---------- копия данных и обмен с другим устройством
    @app.get("/api/backup")
    def backup_save():
        return Response(json.dumps(backup.pack(store, settings()), ensure_ascii=False), mimetype="application/json")

    @app.post("/api/backup")
    def backup_load():
        request.max_content_length = 64 * 1024 * 1024  # история за годы больше обычного запроса
        try:
            data = backup.check(request.get_json())
        except backup.Foreign as e:
            log.info("Не копия: %s", e)
            raise Trouble("Это не копия Offloop или она испорчена") from e
        fresh_start = not store.heard()
        count = backup.merge(store, data)
        if fresh_start:  # новое устройство или переустановка: вернуть и настройки
            store.save_settings(clean(data["settings"]))
        google.poke()
        return jsonify(count | {"settings": settings()})

    @app.get("/api/swap")
    def swap_state():
        return jsonify(swap.state())

    @app.post("/api/swap/<what>")
    def swap_do(what):
        if what == "open":
            code = swap.open()
            if not code:
                raise Trouble("Этот компьютер не в домашней сети. Подключи его к тому же Wi-Fi, что и телефон")
            return jsonify(svg=segno.make(code, error="l", micro=False).svg_inline(border=4, omitsize=True))
        if what == "close":
            swap.close()
            return jsonify(swap.state())
        if what != "join":
            return error(404, "not_found", "Нет такого действия")
        try:
            count = swap.join(str(request.get_json().get("text") or ""))
        except requests.RequestException as e:
            log.info("Обмен не получился: %s", e)
            raise Trouble("ПК не отвечает. Проверь, что телефон и ПК в одном Wi-Fi, а Windows разрешила Offloop доступ к сети") from e
        except backup.Foreign as e:
            raise Trouble("Обнови Offloop на обоих устройствах") from e
        if count is None:
            raise Trouble("Это другой QR-код")
        google.poke()
        return jsonify(count)

    # ---------- окно и обновление
    @app.get("/api/window")
    def window_state():
        return jsonify(desktop.state())

    @app.post("/api/window/<what>")
    def window_do(what):
        if what not in ACTIONS:
            return error(404, "not_found", "Нет такого действия")
        desktop.act(what)
        return jsonify(desktop.state())

    @app.put("/api/tray")
    def tray():
        """Что играет и как называются пункты меню: язык знает только страница."""
        data = clean_menu(request.get_json())
        if not data:
            return error(400, "bad_menu", "Нет такого действия")
        desktop.tell(data)
        return jsonify(ok=True)

    @app.get("/api/update")
    def update_state():
        return jsonify(updater.state())

    @app.post("/api/update/<what>")
    def update_do(what):
        if what == "check":
            updater.check()
        elif what == "open":
            updater.opened()
        elif what == "get" and background:
            threading.Thread(target=updater.fetch, daemon=True).start()
        elif what == "get":
            updater.fetch()
        elif what == "install" and updater.stage == "ready":
            if updater.kind == "apk":
                return jsonify(path=str(updater.file) if updater.whole() else None)
            updater.restart = True
            desktop.act("quit")
        else:
            return error(404, "not_found", "Нет такого действия")
        return jsonify(updater.state())

    # ---------- Google
    @app.errorhandler(Trouble)
    def trouble(e):
        return error(400, "google", str(e))

    @app.get("/api/google")
    def google_state():
        return jsonify(google.status())

    @app.post("/api/google/<what>")
    def google_do(what):
        body = request.get_json()
        if what == "client":
            client, secret = str(body.get("id") or "").strip(), str(body.get("secret") or "").strip()
            if not re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", client) or not re.fullmatch(r"[\w-]{10,100}", secret):
                raise Trouble("Это не похоже на ключ Google. Скопируй Client ID и Client secret целиком")
            google.set_client(client, secret)
        elif what == "connect":
            google.connect()
            google.poke()
        elif what == "sync":
            sync_google(bool(body.get("force")))
        elif what == "share":
            return jsonify(svg=segno.make(google.share(), error="l", micro=False).svg_inline(border=4, omitsize=True))
        elif what == "join":
            google.join(str(body.get("text") or ""))
            sync_google()
        elif what == "off":
            google.disconnect()
        elif what == "list" and store.google_list(str(body.get("id"))):
            store.set_google_list(str(body["id"]), on=bool(body.get("on")))
            google.poke()
        else:
            return error(404, "not_found", "Нет такого действия")
        return jsonify(google.status())

    # ---------- настройки
    @app.patch("/api/settings")
    def change():
        body = request.get_json()
        good = clean(body) if isinstance(body, dict) else {}
        store.save_settings(good)
        return jsonify(settings=settings(), ignored=sorted(set(body) - set(good)))

    @app.post("/api/settings/reset")
    def reset():
        seen = {k: settings()[k] for k in ("welcomed", "thanked")}
        store.reset_settings()
        store.save_settings(seen)  # приветствие и просьбу о поддержке показываем один раз
        return jsonify(settings=settings())

    # в самом конце: потокам нужно всё, что объявлено выше
    if background:
        threading.Thread(target=google.run, daemon=True).start()
        if updater.kind:
            threading.Thread(target=updater.run, args=(lambda: settings()["updates"],), daemon=True).start()
    return app
