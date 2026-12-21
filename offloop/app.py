"""Сервер Offloop: отдаёт интерфейс и REST API. Слушает только этот компьютер."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, jsonify, redirect, request, send_from_directory

from . import __version__
from .audius import GENRES, Audius, Offline
from .core import TRAITS, Choice, Track, choose_next, same
from .db import Store
from .settings import clean, defaults

log = logging.getLogger("offloop")
LOCAL = {"127.0.0.1", "localhost"}
ENOUGH = 40  # столько песен с нужной нитью хватает для хорошего выбора


def error(code: int, name: str, text: str):
    return jsonify(error=name, text=text), code


def create_app(store: Store, source: Audius | None = None, background: bool = True) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    source = source or Audius()
    web = Path(__file__).parent / "web"
    filling = threading.Lock()

    def settings() -> dict:
        return defaults() | clean(store.settings())

    # ---------- запас песен
    def fetch(queries: list[dict]) -> int:
        """Набрать песен несколькими запросами сразу. Offline: не ответил ни один."""

        def one(query: dict):
            try:
                return source.candidates(**query)
            except Offline as e:
                return e

        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(one, queries))
        good = [a for a in answers if not isinstance(a, Offline)]
        if not good and answers:
            raise answers[0]
        return store.save_tracks([t for a in good for t in a])

    def around(now: Track) -> list[dict]:
        return [{k: getattr(now, k)} for k in TRAITS if getattr(now, k) is not None]

    def fill_later(now: Track) -> None:
        """Пока играет песня, подобрать запас для следующей."""
        if not background or not filling.acquire(blocking=False):
            return

        def work():
            try:
                pool = store.pool()
                need = [q for q in around(now) if sum(same(now, t, *q) for t in pool) < ENOUGH * 10]
                if need:
                    fetch(need)
            except Offline:
                log.info("Audius не отвечает, запас не пополнен")
            finally:
                store.close()
                filling.release()

        threading.Thread(target=work, daemon=True).start()

    def pick(now: Track | None, hold, skip: frozenset[str]) -> Choice | None:
        s = settings()
        pool = store.pool(s["off"])
        offline = None
        if now is None and len(pool) < ENOUGH:
            fetch([{"genre": g} for g in GENRES if g not in s["off"]])
            pool = store.pool(s["off"])
        elif now and hold:
            # пользователь держит нить: если таких песен мало, ищем именно их
            fits = sum(all(same(now, t, h) for h in hold) for t in pool)
            known = {h: getattr(now, h) for h in hold if getattr(now, h) is not None}
            if fits < ENOUGH // 4 and known:
                try:
                    fetch([known, known | {"offset": 0}])
                    pool = store.pool(s["off"])
                except Offline as e:
                    offline = e

        def choose():
            return choose_next(now, pool, store.for_algorithm(s["love"]), hold, s["power"], s["rest"], skip)

        choice = choose()
        if choice is None:
            if offline:
                raise offline
            genres = [g for g in GENRES if g not in s["off"]]
            if genres:
                fetch([{"genre": g} for g in genres])
                pool = store.pool(s["off"])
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
        log.warning("Audius: %s", e)
        return error(503, "offline", "Нет связи с Audius")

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
        pool = store.pool(s["off"])
        history = store.for_algorithm(s["love"])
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
        return jsonify(track=store.track(choice.track.id), by=choice.by, released=choice.released)

    @app.get("/api/search")
    def search():
        genre, text = request.args.get("genre"), request.args.get("q", "").strip()
        if genre in GENRES:
            tracks = source.candidates(genre=genre)
        elif text:
            tracks = source.search(text[:200])
        else:
            tracks = []
        store.save_tracks(tracks)
        banned = {t["id"] for t in store.marked("ban")}
        return jsonify(tracks=[t for t in tracks if t["id"] not in banned][:50])

    @app.get("/api/stream/<track_id>")
    def stream(track_id):
        if not store.track(track_id):
            return error(404, "no_track", "Такой песни нет")
        return redirect(source.stream_url(track_id))

    @app.post("/api/tracks/<track_id>/check")
    def check(track_id):
        """Песня не заиграла: виновата она или связь?"""
        works = source.works(track_id)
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
        fill_later(now)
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
