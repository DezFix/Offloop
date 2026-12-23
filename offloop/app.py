"""Сервер Offloop: отдаёт интерфейс и REST API. Слушает только этот компьютер."""

from __future__ import annotations

import logging
import random
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import segno
from flask import Flask, Response, jsonify, request, send_from_directory

from . import __version__
from .core import LEARN_FIRST, Choice, Track, anchors, choose_next, experiment_share, learn, listener, shelf
from .db import Store
from .google import Google, Trouble
from .holidays import choose as choose_festive, current, started
from .info import Info
from .settings import clean, defaults
from .update import Updater
from .window import ACTIONS, Desktop
from .youtube import GENRES, Gone, Offline, YouTube

log = logging.getLogger("offloop")
LOCAL = {"127.0.0.1", "localhost"}
ENOUGH = 40  # столько песен хватает для хорошего выбора
REASONS = ("near", "try", "holiday")  # почему выбрана песня


def error(code: int, name: str, text: str):
    return jsonify(error=name, text=text), code


def create_app(store: Store, youtube: YouTube | None = None, info: Info | None = None, google: Google | None = None, background: bool = True, today=date.today,
               updater: Updater | None = None, desktop=None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    youtube, info = youtube or YouTube(), info or Info()
    google = google or Google(store)
    updater, desktop = updater or Updater(Path(store.path).parent), desktop or Desktop()
    if background:
        threading.Thread(target=google.run, daemon=True).start()
        if updater.kind:
            threading.Thread(target=updater.run, args=(lambda: settings()["updates"],), daemon=True).start()
    web = Path(__file__).parent / "web"
    filling, guard, festive_guard = threading.Lock(), threading.Lock(), threading.Lock()
    exploring: dict[str, threading.Lock] = {}

    def settings() -> dict:
        return defaults() | clean(store.settings())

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
            history=store.history(),
            playlists=store.playlists(),
        )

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

        later(ahead)
        links = store.links([t.id for t, _, _ in history.rated])
        found = shelf(store.pool(s["off"]), history, links, s["rest"], 12)
        return jsonify(tracks=[store.track(t.id) for t in found])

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
        if name and body.get("holiday") == name:  # праздник мог закончиться, пока приложение открыто
            choice, spare = pick_festive(name, "en" if body.get("lang") == "en" else "ru", skip), None
        else:
            if now and store.seasonal(now.id):
                now = None
            choice, spare = pick(now, skip, wish if isinstance(wish, bool) else None)
        if not choice:
            return error(404, "empty", "Нечего предложить")
        warm([c.track.id for c in (choice, spare) if c])

        def public(c: Choice) -> dict:
            to = store.track(c.to) if c.to else None
            return {"track": store.track(c.track.id), "by": c.by, "to": to and to["title"]}

        return jsonify(**public(choice), alt=public(spare) if spare else None)

    @app.get("/api/search")
    def search():
        genre, text = request.args.get("genre"), request.args.get("q", "").strip()
        playlist = request.args.get("list", "")
        genre = genre if genre in GENRES else None
        tracks, lists = [], []
        if re.fullmatch(r"[\w-]{10,80}", playlist):
            tracks = youtube.playlist(playlist, genre)
        elif genre:
            lists = youtube.genre_lists(genre)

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
        return jsonify(tracks=[t for t in tracks if t["id"] not in banned][:100], lists=lists[:9])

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

    @app.get("/api/artists/<artist_id>")
    def artist(artist_id):
        if not re.fullmatch(r"yt:[\w-]{10,60}", artist_id):
            return error(404, "no_artist", "Такого артиста нет")
        lang = "en" if request.args.get("lang") == "en" else "ru"
        kind = "artist" if lang == "ru" else "artist-en"
        known = store.info(artist_id, kind)
        if known is None:
            known = youtube.artist(artist_id, lang)
            store.save_tracks(known["tracks"])
            store.save_info(artist_id, kind, known)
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
        store.rate_last_play(track_id, (1 if kind == "like" else -1) if on else 0)
        return jsonify(ok=True)

    @app.post("/api/history/clear")
    def clear():
        store.clear_history()
        return jsonify(ok=True)

    # ---------- плейлисты
    @app.post("/api/playlists")
    def add_playlist():
        name = str(request.get_json().get("name") or "").strip()[:80]
        if not name:
            return error(400, "no_name", "Нужно название")
        google.poke()
        return jsonify(id=store.add_playlist(name))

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

    @app.get("/api/update")
    def update_state():
        return jsonify(updater.state())

    @app.post("/api/update/<what>")
    def update_do(what):
        if what == "check":
            updater.check()
        elif what == "get" and background:
            threading.Thread(target=updater.fetch, daemon=True).start()
        elif what == "get":
            updater.fetch()
        elif what == "install" and updater.stage == "ready":
            if updater.kind == "apk":
                return jsonify(path=str(updater.file) if updater.whole() else None)
            updater.restart = True
            desktop.act("close")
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
            later(lambda: google.sync(bool(body.get("force")))) if background else google.sync(bool(body.get("force")))
        elif what == "share":
            return jsonify(svg=segno.make(google.share(), error="l", micro=False).svg_inline(border=4, omitsize=True))
        elif what == "join":
            google.join(str(body.get("text") or ""))
            later(google.sync) if background else google.sync()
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

    return app
