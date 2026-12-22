"""Сервер Offloop: отдаёт интерфейс и REST API. Слушает только этот компьютер."""

from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, redirect, request, send_from_directory

from . import __version__
from .audius import GENRES, Audius, Offline
from .core import TRAITS, Choice, Track, choose_next, same
from .db import PREFIX, Store
from .settings import clean, defaults
from .youtube import Gone, YouTube

log = logging.getLogger("offloop")
LOCAL = {"127.0.0.1", "localhost"}
ENOUGH = 40  # столько песен с нужной нитью хватает для хорошего выбора


def error(code: int, name: str, text: str):
    return jsonify(error=name, text=text), code


def create_app(store: Store, sources: dict | None = None, background: bool = True) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    sources = sources or {"youtube": YouTube(), "audius": Audius()}
    web = Path(__file__).parent / "web"
    filling, exploring = threading.Lock(), threading.Lock()

    def settings() -> dict:
        return defaults() | clean(store.settings())

    def source_of(track_id: str):
        name = next((n for n, prefix in PREFIX.items() if track_id.startswith(prefix)), None)
        return sources.get(name)

    # ---------- запас песен
    def songs(s: dict) -> list[Track]:
        return store.pool(s["off"], s["sources"])

    def fetch(queries: list[dict], names: list[str]) -> None:
        """Набрать песен несколькими запросами сразу. Offline: не ответил ни один."""

        def one(job):
            name, query = job
            try:
                return sources[name].candidates(**query)
            except Offline as e:
                log.info("%s не отвечает: %s", name, e)
                return e

        jobs = [(n, q) for n in names for q in queries if n != "youtube" or set(q) & {"genre", "mood"}]
        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(one, jobs))
        good = [a for a in answers if not isinstance(a, Offline)]
        if not good and answers:
            raise answers[0]
        store.save_tracks([t for a in good for t in a])

    def explore(track_id: str) -> None:
        """Найти похожие песни, если их ещё не искали или все уже звучали."""
        if not track_id.startswith(PREFIX["youtube"]) or "youtube" not in settings()["sources"]:
            return
        with exploring:  # запасной поток и выбор песни не должны искать одно и то же
            left = set(store.near(track_id)) - store.heard()
            if len(left) >= ENOUGH // 2:
                return
            found = sources["youtube"].candidates(near=track_id)
            store.save_tracks(found)
            store.save_near(track_id, [t["id"] for t in found])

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

    def fill(now: Track) -> None:
        """Пока играет песня, подобрать запас для следующей."""
        explore(now.id)
        s = settings()
        pool = songs(s)
        around = [{k: getattr(now, k)} for k in ("mood", "tempo", "genre") if getattr(now, k) is not None]
        need = [q for q in around if sum(same(now, t, *q) for t in pool) < ENOUGH * 10]
        if need:
            fetch(need, s["sources"])

    def warm(track_id: str) -> None:
        """Узнать адрес звука заранее, чтобы песня началась сразу."""
        if not background or not track_id.startswith(PREFIX["youtube"]):
            return

        def run():
            try:
                sources["youtube"].sound(track_id)
            except (Offline, Gone) as e:
                log.info("Звук заранее не открылся: %s", e)

        threading.Thread(target=run, daemon=True).start()

    def pick(now: Track | None, hold, skip: frozenset[str]) -> Choice | None:
        s = settings()
        if hold and "audius" not in s["sources"]:  # темп знает только Audius
            hold = tuple(h for h in hold if h != "tempo") or None
        offline = None
        if now:
            try:
                explore(now.id)
                now = store.core_track(now.id)
            except Offline as e:
                offline = e
        pool = songs(s)
        genres = [g for g in GENRES if g not in s["off"]]
        if len(pool) < ENOUGH and genres:
            try:
                fetch([{"genre": g} for g in [g for g in genres if g in s["love"]] or genres], s["sources"])
                pool = songs(s)
            except Offline as e:
                if not pool:
                    raise
                offline = e
        if now and hold:
            # пользователь держит нить: если таких песен мало, ищем именно их
            fits = sum(all(same(now, t, h) for h in hold) for t in pool)
            known = {h: getattr(now, h) for h in hold if h != "near" and getattr(now, h) is not None}
            if fits < ENOUGH // 4 and known:
                try:
                    fetch([known, known | {"offset": 0}], s["sources"])
                    pool = songs(s)
                except Offline as e:
                    offline = e

        def choose():
            return choose_next(now, pool, store.for_algorithm(s["love"]), hold, s["power"], s["rest"], skip)

        choice = choose()
        if choice is None:
            if offline:
                raise offline
            if genres:
                fetch([{"genre": g} for g in genres], s["sources"])
                pool = songs(s)
                choice = choose()
        return choice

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
            "default-src 'self'; img-src 'self' data: https:; media-src 'self' https:; "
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
        return send_from_directory(web, "index.html", max_age=0)

    @app.get("/web/<path:name>")
    def files(name):
        return send_from_directory(web, name, max_age=0)

    # ---------- состояние
    @app.get("/api/state")
    def state():
        return jsonify(
            version=__version__,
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
        pool = songs(s)
        # ищем рядом с тем, что понравилось; пока похожих мало, берём из всего запаса
        seeds = store.favourites(3)
        near = {i for seed in seeds for i in store.near(seed)}
        history = store.for_algorithm(s["love"])
        heard = store.heard()
        close = [t for t in pool if t.id in near and t.id not in heard]
        if len(close) >= ENOUGH:
            pool = close
        later(lambda: [explore(seed) for seed in seeds])
        found: list[str] = []
        for _ in range(12):
            choice = choose_next(None, pool, history, (), "mid", s["rest"], frozenset(found))
            if not choice:
                break
            found.append(choice.track.id)
        return jsonify(tracks=[store.track(i) for i in found])

    # ---------- музыка
    @app.post("/api/next")
    def next_track():
        body = request.get_json()
        hold = body.get("hold")
        if hold is not None and (not isinstance(hold, list) or any(h not in TRAITS for h in hold)):
            return error(400, "bad_hold", "Неизвестная черта")
        now = store.core_track(body.get("now"))
        choice = pick(now, None if hold is None else tuple(hold), frozenset(map(str, body.get("skip") or [])))
        if not choice:
            return error(404, "empty", "Нечего предложить")
        warm(choice.track.id)
        return jsonify(track=store.track(choice.track.id), by=choice.by, released=choice.released)

    @app.get("/api/search")
    def search():
        genre, text = request.args.get("genre"), request.args.get("q", "").strip()
        playlist = request.args.get("list", "")
        genre = genre if genre in GENRES else None
        names = settings()["sources"]
        youtube = sources["youtube"] if "youtube" in names else None
        audius = sources["audius"] if "audius" in names else None
        tracks, lists, failed = [], [], None

        def ask(what):  # один источник молчит: показываем, что нашёл другой
            nonlocal failed
            try:
                return what()
            except Offline as e:
                failed = e
                return []

        if youtube and re.fullmatch(r"[\w-]{10,80}", playlist):
            tracks = ask(lambda: youtube.playlist(playlist, genre))
        elif genre:
            if youtube:
                lists = ask(lambda: youtube.genre_lists(genre))
                with ThreadPoolExecutor(3) as pool:
                    parts = list(pool.map(lambda p: ask(lambda: youtube.playlist(p["id"], genre)), lists[:3]))
                # по очереди из каждого плейлиста
                tracks = [p[n] for n in range(max(map(len, parts), default=0)) for p in parts if n < len(p)]
            if audius:
                tracks += ask(lambda: audius.candidates(genre=genre, offset=0))
        elif text:
            for source in filter(None, (youtube, audius)):
                tracks += ask(lambda: source.search(text[:200]))
        if failed and not tracks and not lists:
            raise failed
        tracks = list({t["id"]: t for t in tracks}.values())
        store.save_tracks(tracks)
        banned = {t["id"] for t in store.marked("ban")}
        return jsonify(tracks=[t for t in tracks if t["id"] not in banned][:100], lists=lists[:9])

    @app.get("/api/stream/<track_id>")
    def stream(track_id):
        if not store.track(track_id):
            return error(404, "no_track", "Такой песни нет")
        source = source_of(track_id)
        if not isinstance(source, YouTube):
            return redirect(source.stream_url(track_id))
        # звук YouTube идёт через нас: напрямую браузер не даст его обработать
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("Range", ""))
        start, end = (int(asked[1]), int(asked[2]) if asked[2] else None) if asked else (0, None)
        try:
            first, size, mime = source.chunk(track_id, start, end)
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
                data = source.chunk(track_id, at, last)[0]

        response = Response(body(), 206 if asked else 200, mimetype=mime)
        response.headers["Accept-Ranges"] = "bytes"
        response.headers["Content-Length"] = str(last - start + 1)
        if asked:
            response.headers["Content-Range"] = f"bytes {start}-{last}/{size}"
        return response

    @app.post("/api/tracks/<track_id>/check")
    def check(track_id):
        """Песня не заиграла: виновата она или связь?"""
        source = source_of(track_id)
        works = bool(source) and source.works(track_id)
        if not works:
            store.set_broken(track_id)
        return jsonify(works=works)

    @app.post("/api/plays")
    def play():
        body = request.get_json()
        now = store.core_track(body.get("track"))
        if not now:
            return error(404, "no_track", "Такой песни нет")
        by = [t for t in TRAITS if t in (body.get("by") or [])]
        play_id = store.add_play(now.id, body.get("prev"), by, bool(body.get("jump")))
        later(lambda: fill(now))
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
        return jsonify(id=store.add_playlist(name))

    @app.delete("/api/playlists/<int:playlist>")
    def drop_playlist(playlist):
        store.drop_playlist(playlist)
        return jsonify(ok=True)

    @app.route("/api/playlists/<int:playlist>/<track_id>", methods=["PUT", "DELETE"])
    def item(playlist, track_id):
        if not store.track(track_id) or playlist not in {p["id"] for p in store.playlists()}:
            return error(404, "not_found", "Нет такой песни или плейлиста")
        store.set_item(playlist, track_id, request.method == "PUT")
        return jsonify(ok=True)

    # ---------- настройки
    @app.patch("/api/settings")
    def change():
        body = request.get_json()
        good = clean(body) if isinstance(body, dict) else {}
        store.save_settings(good)
        return jsonify(settings=settings(), ignored=sorted(set(body) - set(good)))

    @app.post("/api/settings/reset")
    def reset():
        store.reset_settings()
        return jsonify(settings=settings())

    return app
