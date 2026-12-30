"""Хранилище Offloop: один файл SQLite, только стандартная библиотека."""

from __future__ import annotations

import json
import random
import sqlite3
import threading
import time
from pathlib import Path
from uuid import uuid4

from . import ailist
from .core import DAY, History, Play, Track, fade
from .holidays import ONLY_THEN

SCHEMA = """
CREATE TABLE IF NOT EXISTS track(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, artist_id TEXT NOT NULL,
  mood TEXT, genre TEXT, duration INTEGER NOT NULL DEFAULT 0, art TEXT, link TEXT,
  checked REAL NOT NULL, broken INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS play(
  id INTEGER PRIMARY KEY, track TEXT NOT NULL REFERENCES track(id), prev TEXT, by TEXT NOT NULL DEFAULT '[]',
  jump INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL, heard REAL NOT NULL DEFAULT 0,
  value REAL NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS play_at ON play(at);
CREATE TABLE IF NOT EXISTS mark(
  track TEXT NOT NULL REFERENCES track(id), kind TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(track, kind));
CREATE TABLE IF NOT EXISTS playlist(id INTEGER PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS artist_ban(artist TEXT PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS gone(what TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(what, key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS playlist_item(
  playlist INTEGER NOT NULL REFERENCES playlist(id) ON DELETE CASCADE, track TEXT NOT NULL REFERENCES track(id),
  at REAL NOT NULL, PRIMARY KEY(playlist, track));
CREATE TABLE IF NOT EXISTS near(
  seed TEXT NOT NULL REFERENCES track(id), track TEXT NOT NULL REFERENCES track(id), 
  rank INTEGER NOT NULL DEFAULT 100, PRIMARY KEY(seed, track)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS info(
  id TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(id, kind));
CREATE TABLE IF NOT EXISTS google(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS google_list(
  remote TEXT PRIMARY KEY, playlist INTEGER, title TEXT NOT NULL DEFAULT '', count INTEGER NOT NULL DEFAULT 0,
  "on" INTEGER NOT NULL DEFAULT 0, gone INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS google_kind(track TEXT PRIMARY KEY, music INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS google_base(list TEXT NOT NULL, track TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(list, track));
CREATE TABLE IF NOT EXISTS holiday(
  name TEXT NOT NULL, track TEXT NOT NULL REFERENCES track(id), lists INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(name, track)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS find(
  kind TEXT NOT NULL, track TEXT NOT NULL REFERENCES track(id), fans INTEGER NOT NULL DEFAULT 0, near INTEGER NOT NULL DEFAULT 1,
  at REAL NOT NULL, PRIMARY KEY(kind, track)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS setting(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
VERSION = 4
OURS = "id LIKE 'yt:%'"  # песни убранных источников остаются в базе, но не показываются
SEASONAL = "(SELECT track FROM holiday WHERE name IN ({}))".format(",".join(f"'{n}'" for n in ONLY_THEN))
# общие новинки не подбирались под вкус: в обычный подбор они попадают, только если уже понравились
FOREIGN = "(SELECT track FROM find WHERE near=0 AND track NOT IN (SELECT track FROM play WHERE value>0))"
# музыка из игр и кино тоже: в обычный подбор идёт только та, что нашлась и по вкусу или уже понравилась
WORLDLY = ("(SELECT h.track FROM holiday h JOIN track w ON w.id=h.track WHERE h.name IN ('game','screen') AND w.genre IS NULL "
           "AND h.track NOT IN (SELECT track FROM near) AND h.track NOT IN (SELECT track FROM mark WHERE kind='like') "
           "AND h.track NOT IN (SELECT track FROM play WHERE value>0 AND by NOT LIKE '%holiday%'))")

TRACK_FIELDS = "id title artist artist_id mood genre duration art link".split()
CORE_FIELDS = "id title artist artist_id mood genre".split()
ALLOWED = "NOT barred(artist_id, artist, title)"  # артиста не запретили и это не ИИ: см. Store.barred


def to_track(row) -> Track:
    return Track(**{k: row[k] for k in CORE_FIELDS})


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._local = threading.local()
        self._rules, self._ai, self._stale = {"off": True}, None, True
        with self.db as db:
            near = {r["name"] for r in db.execute("PRAGMA table_info(near)")}
            if near and "rank" not in near:  # база версии 0.2: место в списке неизвестно, похожие найдутся заново
                db.execute("DROP TABLE near")
            before = db.execute("PRAGMA user_version").fetchone()[0]
            db.executescript(SCHEMA)
            if 0 < before < 3 and db.execute("SELECT 1 FROM play LIMIT 1").fetchone():
                # до версии 3 интерфейс был только русский: у тех, кто им пользовался, язык сам не меняется
                db.execute("INSERT OR IGNORE INTO setting VALUES('lang', '\"ru\"')")
            db.execute(f"PRAGMA user_version={VERSION}")
            if "uid" not in {r["name"] for r in db.execute("PRAGMA table_info(playlist)")}:
                # uid: один и тот же плейлист на разных устройствах; named: когда назван; taste: учитывать во вкусе
                for column in ("uid TEXT NOT NULL DEFAULT ''", "named REAL NOT NULL DEFAULT 0", "taste INTEGER NOT NULL DEFAULT 0"):
                    db.execute(f"ALTER TABLE playlist ADD COLUMN {column}")
                db.execute("UPDATE playlist SET uid=lower(hex(randomblob(16))), named=at")
            # до 0.3.12 связь с YouTube переживала удалённый плейлист и доставалась новому с тем же номером
            db.execute('UPDATE google_list SET playlist=NULL, "on"=0 WHERE playlist NOT IN (SELECT id FROM playlist)')
            self._stale = True  # до этого таблиц могло ещё не быть
            # когда начали пользоваться: у давних пользователей считаем с первой песни
            db.execute("INSERT OR IGNORE INTO info SELECT 'app', 'since', '{}', COALESCE(MIN(at), ?) FROM play", (time.time(),))

    @property
    def db(self) -> sqlite3.Connection:
        """Своё соединение у каждого потока."""
        if not hasattr(self._local, "db"):
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            db.create_function("barred", 3, self.barred)
            self._local.db = db
        if self._stale:
            self._stale = False
            self._rules = self._load_rules(self._local.db)
        return self._local.db

    def close(self) -> None:
        if hasattr(self._local, "db"):
            self._local.db.close()
            del self._local.db

    # ---------- кого не включать самому
    def _load_rules(self, db) -> dict:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='artist_ban'").fetchone():  # база только создаётся
            return {"off": True}
        bans = db.execute("SELECT * FROM artist_ban").fetchall()
        noai = db.execute("SELECT value FROM setting WHERE key='noai'").fetchone()
        if self._ai is None:
            known = db.execute("SELECT value FROM info WHERE id='ai' AND kind='list'").fetchone()
            known = json.loads(known["value"]) if known else {}
            self._ai = frozenset(known.get("names", ())), frozenset(known.get("songs", ()))
        names, songs = self._ai if not noai or noai["value"] == "true" else (frozenset(), frozenset())
        liked = db.execute("SELECT DISTINCT t.artist_id FROM mark m JOIN track t ON t.id=m.track WHERE m.kind='like'")
        return {"ids": frozenset(r["artist"] for r in bans), "names": tuple(f", {r['name'].lower()}, " for r in bans if r["name"]),
                "ai": names, "songs": songs, "loved": frozenset(r["artist_id"] for r in liked) - {""},
                "off": not bans and not names, "seen": {}}

    def barred(self, artist_id: str, artist: str, title: str) -> bool:
        """Артист запрещён, в том числе как приглашённый, или его музыку делает ИИ. Любимых список ИИ не касается."""
        rules = self._rules
        if rules["off"]:
            return False
        key = artist_id, artist, title
        if key not in rules["seen"]:
            rules["seen"][key] = (
                artist_id in rules["ids"]
                or any(f", {artist.lower()}, ".find(name) > 0 for name in rules["names"])  # 0: это главный артист, его узнаём по номеру
                or (bool(rules["ai"]) and artist_id not in rules["loved"] and ailist.matches(artist, title, rules["ai"], rules["songs"]))
            )
        return rules["seen"][key]

    def ban_artist(self, artist: str, name: str, on: bool, at: float | None = None) -> None:
        with self.db as db:
            if on:
                db.execute("INSERT OR REPLACE INTO artist_ban VALUES(?,?,?)", (artist, name, at or time.time()))
                db.execute("DELETE FROM gone WHERE what='artist' AND key=?", (artist,))
            elif db.execute("DELETE FROM artist_ban WHERE artist=?", (artist,)).rowcount:
                self._went(db, "artist", artist, at)
        self._stale = True

    def banned_artists(self) -> list[dict]:
        return [{"id": r["artist"], "name": r["name"]} for r in self.db.execute("SELECT * FROM artist_ban ORDER BY at DESC")]

    def name_of(self, artist: str) -> str:
        """Имя артиста. У песни их бывает несколько через запятую, а запятая бывает и в самом имени: самое короткое и есть он один."""
        r = self.db.execute("SELECT artist FROM track WHERE artist_id=? ORDER BY length(artist) LIMIT 1", (artist,)).fetchone()
        return r["artist"] if r else ""

    def save_ai(self, found: dict) -> None:
        self.save_info("ai", "list", found)
        self._ai, self._stale = None, True

    @staticmethod
    def _went(db, what: str, key: str, at: float | None = None) -> None:
        """Запомнить удаление: при обмене с другим устройством оно не должно вернуться."""
        db.execute("INSERT INTO gone VALUES(?,?,?) ON CONFLICT DO UPDATE SET at=MAX(at,excluded.at)", (what, key, at or time.time()))

    # ---------- песни
    def save_tracks(self, tracks: list[dict]) -> int:
        now = time.time()
        names = ",".join(TRACK_FIELDS)
        marks = ",".join(":" + f for f in TRACK_FIELDS)
        # радио и поиск YouTube не знают жанра: не стираем то, что уже известно из плейлистов
        keep = {"mood", "genre"}
        update = ",".join(f"{f}=COALESCE(excluded.{f},{f})" if f in keep else f"{f}=excluded.{f}" for f in TRACK_FIELDS[1:])
        with self.db as db:
            db.executemany(
                f"INSERT INTO track({names},checked) VALUES({marks},:checked) "
                f"ON CONFLICT(id) DO UPDATE SET {update},checked=excluded.checked,broken=0",
                [{**t, "checked": now} for t in tracks],
            )
        return len(tracks)

    def track(self, track_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM track WHERE id=?", (track_id,)).fetchone()
        return self.public(row) if row else None

    def core_track(self, track_id: str | None) -> Track | None:
        row = self.db.execute("SELECT * FROM track WHERE id=?", (track_id,)).fetchone()
        return to_track(row) if row else None

    # ---------- похожие песни
    def links(self, seeds) -> dict[str, dict[str, int]]:
        """Похожие песни и их место в списке."""
        found: dict[str, dict[str, int]] = {}
        seeds = list(dict.fromkeys(seeds))
        for n in range(0, len(seeds), 500):
            part = seeds[n : n + 500]
            for r in self.db.execute(f"SELECT * FROM near WHERE seed IN ({','.join('?' * len(part))})", part):
                found.setdefault(r["seed"], {})[r["track"]] = r["rank"]
        return found

    def save_near(self, seed: str, ranks: dict[str, int]) -> None:
        with self.db as db:
            db.executemany(
                "INSERT INTO near(seed,track,rank) VALUES(?,?,?) ON CONFLICT DO UPDATE SET rank=MIN(rank,excluded.rank)",
                [(seed, t, rank) for t, rank in ranks.items()],
            )
            # у самой песни жанр может быть неизвестен: берём тот, что преобладает у похожих
            rows = db.execute(
                "SELECT t.genre AS name, COUNT(*) AS n FROM near JOIN track t ON t.id=near.track "
                "WHERE seed=? AND rank<100 AND t.genre IS NOT NULL GROUP BY name ORDER BY n DESC", (seed,),
            ).fetchall()
            if rows and rows[0]["n"] >= 3 and rows[0]["n"] * 2 > sum(r["n"] for r in rows):
                db.execute("UPDATE track SET genre=? WHERE id=? AND genre IS NULL", (rows[0]["name"], seed))

    def set_genre(self, track: str, genre: str) -> None:
        with self.db as db:
            db.execute("UPDATE track SET genre=? WHERE id=? AND genre IS NULL", (genre, track))

    # ---------- сведения из открытых баз
    def info(self, key: str, kind: str, days: float = 30) -> dict | None:
        row = self.db.execute("SELECT * FROM info WHERE id=? AND kind=?", (key, kind)).fetchone()
        if not row or time.time() - row["at"] > (days if row["value"] != "{}" else min(days, 3)) * DAY:
            return None
        return json.loads(row["value"])

    def save_info(self, key: str, kind: str, value: dict) -> None:
        with self.db as db:
            db.execute("INSERT OR REPLACE INTO info VALUES(?,?,?,?)", (key, kind, json.dumps(value, ensure_ascii=False), time.time()))

    # ---------- миксы на темы
    def mix(self, theme: str) -> dict | None:
        """Последний собранный микс: день, песни и сколько раз тему открывали. Не устаревает: пригодится без сети."""
        row = self.db.execute("SELECT value FROM info WHERE id=? AND kind='mix'", (theme,)).fetchone()
        return json.loads(row["value"]) if row else None

    def mixes(self) -> dict[str, int]:
        """Сколько раз открывали каждую тему."""
        return {r["id"]: json.loads(r["value"])["opened"] for r in self.db.execute("SELECT id, value FROM info WHERE kind='mix'")}

    # ---------- недослушанные списки
    def save_resume(self, key: str, value: dict | None, keep: int = 6) -> None:
        """Место в плейлисте, альбоме или миксе. None: дослушан."""
        with self.db as db:
            db.execute("DELETE FROM info WHERE id=? AND kind='resume'", (key,))
            if value:
                db.execute("INSERT INTO info VALUES(?,'resume',?,?)", (key, json.dumps(value, ensure_ascii=False), time.time()))
            db.execute("DELETE FROM info WHERE kind='resume' AND id NOT IN (SELECT id FROM info WHERE kind='resume' ORDER BY at DESC, rowid DESC LIMIT ?)", (keep,))

    def save_spot(self, track_id: str, at: float) -> None:
        """Место, где остановилась последняя песня."""
        with self.db as db:
            db.execute("DELETE FROM info WHERE kind='spot'")
            db.execute("INSERT INTO info VALUES(?,'spot',?,?)", (track_id, json.dumps(at), time.time()))

    def spot(self) -> dict | None:
        r = self.db.execute("SELECT id, value FROM info WHERE kind='spot'").fetchone()
        return {"id": r["id"], "at": json.loads(r["value"])} if r else None

    def resumes(self) -> list[dict]:
        found = []
        for r in self.db.execute("SELECT id, value FROM info WHERE kind='resume' ORDER BY at DESC, rowid DESC").fetchall():
            value = json.loads(r["value"])
            tracks = self.playable(value.pop("tracks"))
            if tracks or r["id"].isdigit():  # у своего плейлиста песни берутся из него самого
                found.append({"id": r["id"], **value, "tracks": tracks})
        return found

    def playable(self, ids: list[str], auto: bool = False) -> list[dict]:
        """Песни в том же порядке, без сломанных и запрещённых. auto: выбирает приложение, поэтому и без запрещённых артистов."""
        marks = ",".join("?" * len(ids))
        rows = {r["id"]: self.public(r) for r in self.db.execute(
            f"SELECT * FROM track WHERE id IN ({marks}) AND broken=0 AND id NOT IN (SELECT track FROM mark WHERE kind='ban')" + f" AND {ALLOWED}" * auto, ids)}
        return [rows[i] for i in ids if i in rows]

    def top_artists(self, count: int) -> list[dict]:
        """Кого слушают чаще всего. Пропущенные и праздничные песни не считаются."""
        rows = self.db.execute(  # MAX(p.at): имя и картинка берутся из последней песни артиста
            "SELECT t.artist_id AS id, t.artist AS name, t.art AS art, MAX(p.at), COUNT(*) AS n FROM play p JOIN track t ON t.id=p.track "
            f"WHERE t.artist_id LIKE 'yt:%' AND p.value>=0 AND p.heard>=30 AND p.by NOT LIKE '%holiday%' AND t.id NOT IN {SEASONAL} "
            "GROUP BY t.artist_id ORDER BY n DESC, MAX(p.at) DESC LIMIT ?", (count,),
        ).fetchall()
        found = []
        for r in rows:
            known = self.info(r["id"], "artist") or self.info(r["id"], "artist-en") or {}
            found.append({"id": r["id"], "name": known.get("name") or r["name"].split(", ")[0], "art": known.get("art") or r["art"]})
        return found

    def days(self) -> int:
        """Сколько дней человек пользуется приложением."""
        since = self.db.execute("SELECT at FROM info WHERE id='app' AND kind='since'").fetchone()["at"]
        return max(0, int((time.time() - since) // DAY))

    def heard(self) -> set[str]:
        return {r["track"] for r in self.db.execute("SELECT DISTINCT track FROM play")}

    def heard_of(self, artist: str) -> int:
        """Сколько разных песен артиста человек слушал."""
        return self.db.execute("SELECT COUNT(DISTINCT p.track) AS n FROM play p JOIN track t ON t.id=p.track WHERE t.artist_id=? AND p.heard>=30", (artist,)).fetchone()["n"]

    def favourites(self, count: int) -> list[str]:
        """Случайные песни, которые понравились: от них ищем новое."""
        rows = self.db.execute(
            f"SELECT id AS track FROM track WHERE {OURS} AND id NOT IN (SELECT track FROM mark WHERE kind='ban') AND id NOT IN {SEASONAL} AND {ALLOWED} AND "
            "(id IN (SELECT track FROM mark WHERE kind='like') OR id IN (SELECT i.track FROM playlist_item i JOIN playlist p ON p.id=i.playlist WHERE p.taste=1) OR id IN (SELECT track FROM play WHERE value>0 AND by NOT LIKE '%holiday%'))"
        ).fetchall()
        return [r["track"] for r in random.sample(rows, min(count, len(rows)))]

    @staticmethod
    def public(row) -> dict:
        return {k: row[k] for k in TRACK_FIELDS}

    def set_broken(self, track_id: str) -> None:
        with self.db as db:
            db.execute("UPDATE track SET broken=1 WHERE id=?", (track_id,))

    def pool(self, genres_off: list[str] = ()) -> list[Track]:
        """Песни, которые можно предложить."""
        marks = ",".join("?" * len(genres_off))
        cursor = self.db.cursor()
        cursor.row_factory = None  # песен тысячи: простые кортежи и только нужные поля заметно быстрее
        rows = cursor.execute(
            f"SELECT {','.join(CORE_FIELDS)} FROM track WHERE broken=0 AND {OURS} AND id NOT IN (SELECT track FROM mark WHERE kind='ban') AND {ALLOWED} "
            "AND (duration BETWEEN 60 AND 720 OR id IN (SELECT track FROM mark WHERE kind='like')) "  # вступления с альбомов сами не включаются
            f"AND id NOT IN {SEASONAL} AND id NOT IN {FOREIGN} AND id NOT IN {WORLDLY} AND (genre IS NULL OR genre NOT IN ({marks}))",
            tuple(genres_off),
        )
        return [Track(*r) for r in rows]

    # ---------- праздники
    def save_holiday(self, name: str, found: dict[str, tuple[dict, int]]) -> None:
        self.save_tracks([t for t, _ in found.values()])
        with self.db as db:
            db.executemany("INSERT OR REPLACE INTO holiday VALUES(?,?,?)", [(name, i, n) for i, (_, n) in found.items()])

    def holiday(self, name: str) -> list[tuple[Track, int]]:
        """Песни праздника и в скольких подборках каждая встретилась."""
        rows = self.db.execute(
            "SELECT t.*, h.lists FROM holiday h JOIN track t ON t.id=h.track "
            f"WHERE h.name=? AND t.broken=0 AND t.id NOT IN (SELECT track FROM mark WHERE kind='ban') AND {ALLOWED}", (name,),
        )
        return [(to_track(r), r["lists"]) for r in rows]

    def seasonal(self, track: str) -> bool:
        return bool(self.db.execute(f"SELECT 1 WHERE ? IN {SEASONAL}", (track,)).fetchone())

    def heard_since(self, at: float) -> dict[str, float]:
        return {r["track"]: r["at"] for r in self.db.execute("SELECT track, MAX(at) AS at FROM play WHERE at>=? GROUP BY track", (at,))}

    # ---------- открытия
    def save_finds(self, kind: str, found: list[tuple[dict, int, bool]]) -> None:
        self.save_tracks([{k: t[k] for k in TRACK_FIELDS} for t, _, _ in found])
        now = time.time()
        with self.db as db:
            db.executemany("INSERT OR IGNORE INTO find VALUES(?,?,?,?,?)", [(kind, t["id"], fans, near, now) for t, fans, near in found])

    def finds(self, kind: str, days: float, genres_off: list[str] = ()) -> list[tuple[Track, bool]]:
        """Найденное за последние дни и подбиралось ли оно под вкус."""
        rows = self.db.execute(
            "SELECT t.*, f.near FROM find f JOIN track t ON t.id=f.track WHERE f.kind=? AND f.at>? AND t.broken=0 "
            f"AND t.id NOT IN (SELECT track FROM mark WHERE kind='ban') AND {ALLOWED}", (kind, time.time() - days * DAY),
        )
        return [(to_track(r), bool(r["near"])) for r in rows if r["genre"] not in genres_off]

    def fans(self, track: str) -> int:
        """Сколько слушателей в месяц у малоизвестного артиста."""
        row = self.db.execute("SELECT fans FROM find WHERE kind='rare' AND track=?", (track,)).fetchone()
        return row["fans"] if row else 0

    # ---------- прослушивания
    def add_play(self, track: str, prev: str | None, by: list[str], jump: bool) -> int:
        with self.db as db:
            return db.execute(
                "INSERT INTO play(track,prev,by,jump,at) VALUES(?,?,?,?,?)",
                (track, prev, json.dumps(by), int(jump), time.time()),
            ).lastrowid

    def end_play(self, play_id: int, heard: float) -> None:
        """Записать, сколько прослушано, и превратить это в оценку перехода."""
        row = self.db.execute(
            "SELECT p.*, t.duration FROM play p JOIN track t ON t.id=p.track WHERE p.id=?", (play_id,)
        ).fetchone()
        if not row:
            return
        heard = max(0.0, heard, row["heard"])
        value = row["value"]
        if abs(value) < 1:  # явная оценка (сердце или запрет) важнее
            done = row["duration"] and heard >= 0.8 * row["duration"]
            value = 0.4 if done else -0.3 if heard < 30 else 0
        with self.db as db:
            db.execute("UPDATE play SET heard=?, value=? WHERE id=?", (heard, value, play_id))

    def rate_last_play(self, track: str, value: float) -> None:
        with self.db as db:
            db.execute(
                "UPDATE play SET value=? WHERE id=(SELECT id FROM play WHERE track=? ORDER BY at DESC, id DESC LIMIT 1)",
                (value, track),
            )

    def history(self, limit: int = 100) -> list[dict]:
        rows = self.db.execute(
            "SELECT t.*, p.by, p.at AS played FROM play p JOIN track t ON t.id=p.track "
            "WHERE p.hidden=0 AND t.id LIKE 'yt:%' ORDER BY p.at DESC, p.id DESC LIMIT ?",
            (limit,),
        )
        return [{**self.public(r), "by": json.loads(r["by"]), "at": r["played"]} for r in rows]

    def portrait(self) -> dict:
        """Цифры для карточки слушателя. Праздничные песни не считаем."""
        ours = f"p.by NOT LIKE '%holiday%' AND p.track NOT IN {SEASONAL}"
        heard = self.db.execute(f"SELECT COUNT(DISTINCT p.track) FROM play p WHERE {ours}").fetchone()[0]
        tries = self.db.execute(f"SELECT COALESCE(SUM(p.value>0),0), COUNT(*) FROM play p WHERE p.by LIKE '%try%' AND p.value<>0 AND {ours}").fetchone()
        years = self.db.execute(
            "SELECT i.value FROM info i WHERE i.kind='facts' AND i.id NOT IN " + SEASONAL + " AND (i.id IN (SELECT track FROM mark WHERE kind='like') "
            f"OR i.id IN (SELECT p.track FROM play p WHERE p.value>0 AND {ours}))"
        )
        decades: dict[int, int] = {}
        for row in years:
            year = str(json.loads(row["value"]).get("year") or "")[:4]
            if year.isdigit():
                decades[int(year) // 10 * 10] = decades.get(int(year) // 10 * 10, 0) + 1
        best = max(decades, key=decades.get, default=None)
        return {"heard": heard, "tries": tuple(tries), "decade": best if best and decades[best] >= 3 else None}

    def clear_history(self) -> None:
        """Приложение забывает прослушивания и всё, чему на них научилось."""
        with self.db as db:
            db.execute("DELETE FROM play")
            db.execute("DELETE FROM info WHERE kind IN ('mix','resume','spot')")
            self._went(db, "history", "")

    def for_algorithm(self, love: list[str]) -> History:
        now = time.time()
        plays = [
            Play(to_track(r), r["played"], r["value"], bool(r["jump"]), tuple(json.loads(r["by"])))
            for r in self.db.execute(
                "SELECT t.*, p.by, p.jump, p.at AS played, p.value FROM play p JOIN track t ON t.id=p.track "
                # праздничные песни не говорят о вкусе
                f"WHERE p.at>? AND p.by NOT LIKE '%holiday%' AND t.id NOT IN {SEASONAL} ORDER BY p.at DESC, p.id DESC LIMIT 400", (now - 180 * DAY,),
            )
        ][::-1]
        marks = self.db.execute("SELECT t.*, m.kind, m.at AS marked FROM mark m JOIN track t ON t.id=m.track "
                                f"WHERE t.id NOT IN {SEASONAL}").fetchall()
        rated = {r["id"] for r in marks} | {p.track.id for p in plays if p.value}
        # перенесённый плейлист рассказывает о вкусе, пока песни из него не оценены здесь
        brought = self.db.execute("SELECT t.*, MAX(i.at) AS added FROM playlist_item i JOIN playlist p ON p.id=i.playlist JOIN track t ON t.id=i.track "
                                  f"WHERE p.taste=1 AND t.id NOT IN {SEASONAL} GROUP BY t.id ORDER BY added DESC LIMIT 300").fetchall()
        tries = [p.value * fade(p.at, now) for p in plays if "try" in p.by]
        return History(
            now=now,
            # за всё время, а не за полгода: иначе старые песни вернулись бы как новые
            # любимое и плейлисты человек уже знает: предлагать их как новое нельзя
            last={r["track"]: r["at"] for r in self.db.execute(
                "SELECT track, MAX(at) AS at FROM (SELECT track, at FROM play UNION ALL SELECT track, at FROM mark WHERE kind='like' "
                "UNION ALL SELECT track, at FROM playlist_item) GROUP BY track")},
            often={r["track"]: r["n"] for r in self.db.execute(
                "SELECT track, COUNT(*) AS n FROM play WHERE at>? GROUP BY track", (now - 30 * DAY,))},
            recent=plays[-40:],
            rated=[(p.track, p.value, p.at) for p in plays if 0 < abs(p.value) < 1]
            + [(to_track(r), 1.0 if r["kind"] == "like" else -1.0, r["marked"]) for r in marks]
            + [(to_track(r), 0.4, r["added"]) for r in brought if r["id"] not in rated],
            tries=(sum(v for v in tries if v > 0), -sum(v for v in tries if v < 0)),
            love=frozenset(love),
            artists=frozenset(r["who"] for r in self.db.execute(
                "SELECT DISTINCT COALESCE(NULLIF(t.artist_id,''),t.artist) AS who FROM play p JOIN track t ON t.id=p.track")),
        )

    # ---------- любимое и запреты
    def set_mark(self, track: str, kind: str, on: bool, at: float | None = None) -> None:
        with self.db as db:
            # прежняя явная оценка больше не действует ни в одном прослушивании, остаётся только «дослушал»
            db.execute("UPDATE play SET value=CASE WHEN heard>0 AND heard>=0.8*(SELECT duration FROM track WHERE id=play.track) THEN 0.4 ELSE 0 END "
                       "WHERE track=? AND abs(value)>=1", (track,))
            if on:
                other = "ban" if kind == "like" else "like"
                db.execute("DELETE FROM mark WHERE track=? AND kind=?", (track, other))
                db.execute("INSERT OR IGNORE INTO mark VALUES(?,?,?)", (track, kind, at or time.time()))
                db.execute("DELETE FROM gone WHERE what='mark' AND key=?", (track,))
            elif db.execute("DELETE FROM mark WHERE track=? AND kind=?", (track, kind)).rowcount:
                self._went(db, "mark", track, at)
        self._stale = True  # любимых артистов список ИИ не касается

    def marked(self, kind: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT t.* FROM mark m JOIN track t ON t.id=m.track WHERE m.kind=? AND t.id LIKE 'yt:%' ORDER BY m.at DESC", (kind,)
        )
        return [self.public(r) for r in rows]

    # ---------- плейлисты
    def playlists(self) -> list[dict]:
        lists = [dict(r) | {"tracks": []} for r in self.db.execute("SELECT id,name FROM playlist ORDER BY id")]
        by_id = {p["id"]: p for p in lists}
        for r in self.db.execute(
            "SELECT i.playlist, t.* FROM playlist_item i JOIN track t ON t.id=i.track WHERE t.id LIKE 'yt:%' ORDER BY i.at, i.rowid"
        ):
            by_id[r["playlist"]]["tracks"].append(self.public(r))
        return lists

    def add_playlist(self, name: str, uid: str = "", at: float | None = None, named: float | None = None, taste: int = 0) -> int:
        at = at or time.time()
        with self.db as db:
            return db.execute("INSERT INTO playlist(name,at,uid,named,taste) VALUES(?,?,?,?,?)", (name, at, uid or uuid4().hex, named or at, taste)).lastrowid

    def rename_playlist(self, playlist: int, name: str, at: float | None = None) -> None:
        with self.db as db:
            db.execute("UPDATE playlist SET name=?, named=? WHERE id=?", (name, at or time.time(), playlist))

    def same_list(self, playlist: int, uid: str) -> None:
        """Плейлист оказался тем же, что на другом устройстве: дальше у них один номер."""
        with self.db as db:
            old = db.execute("SELECT uid FROM playlist WHERE id=?", (playlist,)).fetchone()["uid"]
            if old != uid:
                db.execute("UPDATE playlist SET uid=? WHERE id=?", (uid, playlist))
                db.execute("UPDATE OR REPLACE gone SET key=? || substr(key,33) WHERE what='item' AND substr(key,1,33)=?", (uid, old + "|"))

    def albums(self, playlist: int) -> dict[str, str]:
        """Альбомы песен плейлиста, которые уже известны."""
        rows = self.db.execute(
            "SELECT i.track, f.value FROM playlist_item i JOIN info f ON f.id=i.track AND f.kind='facts' WHERE i.playlist=?", (playlist,))
        return {r["track"]: album for r in rows if (album := json.loads(r["value"]).get("album"))}

    def in_google(self, playlist: int) -> bool:
        return bool(self.db.execute('SELECT 1 FROM google_list WHERE playlist=? AND "on"=1 AND gone=0', (playlist,)).fetchone())

    def listened(self, track: str) -> dict:
        """Сколько раз песню слушали и когда впервые. Случайные включения на несколько секунд не считаются."""
        r = self.db.execute("SELECT COUNT(*) AS plays, MIN(at) AS first FROM play WHERE track=? AND heard>=30", (track,)).fetchone()
        return {"plays": r["plays"], "first": r["first"]}

    def drop_playlist(self, playlist: int, at: float | None = None) -> None:
        with self.db as db:
            if known := db.execute("SELECT uid FROM playlist WHERE id=?", (playlist,)).fetchone():
                self._went(db, "list", known["uid"], at)
                db.execute("DELETE FROM gone WHERE what='item' AND substr(key,1,33)=?", (known["uid"] + "|",))
            db.execute("DELETE FROM playlist WHERE id=?", (playlist,))
            # номер достанется следующему плейлисту: связь с YouTube и место в списке ему передавать нельзя
            db.execute("DELETE FROM info WHERE id=? AND kind='resume'", (str(playlist),))
            db.execute("DELETE FROM google_base WHERE list IN (SELECT remote FROM google_list WHERE playlist=?)", (playlist,))
            db.execute('UPDATE google_list SET playlist=NULL, "on"=0 WHERE playlist=?', (playlist,))

    def set_item(self, playlist: int, track: str, on: bool, at: float | None = None) -> None:
        with self.db as db:
            if on:
                db.execute("INSERT OR IGNORE INTO playlist_item VALUES(?,?,?)", (playlist, track, at or time.time()))
                db.execute("DELETE FROM gone WHERE what='item' AND key=(SELECT uid FROM playlist WHERE id=?) || '|' || ?", (playlist, track))
            elif db.execute("DELETE FROM playlist_item WHERE playlist=? AND track=?", (playlist, track)).rowcount:
                self._went(db, "item", db.execute("SELECT uid FROM playlist WHERE id=?", (playlist,)).fetchone()["uid"] + "|" + track, at)

    # ---------- синхронизация с Google
    def google(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM google WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def set_google(self, **values: str) -> None:
        with self.db as db:
            db.executemany("INSERT OR REPLACE INTO google VALUES(?,?)", list(values.items()))

    def forget_google(self) -> None:
        with self.db as db:
            db.execute("DELETE FROM google WHERE key NOT IN ('client_id','client_secret')")
        self.forget_google_lists()

    def forget_google_lists(self) -> None:
        """Сверять с чистого листа: ничего не удалится ни здесь, ни в YouTube."""
        with self.db as db:
            db.execute("DELETE FROM google_list")
            db.execute("DELETE FROM google_base")

    def google_lists(self) -> list[dict]:
        rows = self.db.execute("SELECT * FROM google_list ORDER BY title")
        return [dict(r) | {"on": bool(r["on"]), "gone": bool(r["gone"])} for r in rows]

    def google_list(self, remote: str) -> dict | None:
        return next((x for x in self.google_lists() if x["remote"] == remote), None)

    def set_google_list(self, remote: str, **values) -> None:
        with self.db as db:
            db.execute("INSERT OR IGNORE INTO google_list(remote) VALUES(?)", (remote,))
            for key in values.keys() & {"playlist", "title", "count", "on", "gone"}:
                db.execute(f'UPDATE google_list SET "{key}"=? WHERE remote=?', (values[key], remote))
            if values.get("on") is False:  # после перерыва сверяем заново, ничего не удаляя
                db.execute("DELETE FROM google_base WHERE list=?", (remote,))

    def google_kinds(self) -> dict[str, bool]:
        """Про какие видео уже известно, музыка это или нет."""
        return {r["track"]: bool(r["music"]) for r in self.db.execute("SELECT * FROM google_kind")}

    def set_google_kinds(self, kinds: dict[str, bool]) -> None:
        with self.db as db:
            db.executemany("INSERT OR REPLACE INTO google_kind VALUES(?,?)", list(kinds.items()))

    def google_base(self, key: str) -> dict[str, float]:
        return {r["track"]: r["at"] for r in self.db.execute("SELECT * FROM google_base WHERE list=?", (key,))}

    def set_google_base(self, key: str, tracks, at: float | None) -> None:
        """at=None: забыть эти песни."""
        with self.db as db:
            if at is None:
                db.executemany("DELETE FROM google_base WHERE list=? AND track=?", [(key, t) for t in tracks])
            else:
                db.executemany("INSERT OR REPLACE INTO google_base VALUES(?,?,?)", [(key, t, at) for t in tracks])

    # ---------- настройки
    def settings(self) -> dict:
        return {r["key"]: json.loads(r["value"]) for r in self.db.execute("SELECT * FROM setting")}

    def save_settings(self, values: dict) -> None:
        with self.db as db:
            db.executemany(
                "INSERT INTO setting VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                [(k, json.dumps(v)) for k, v in values.items()],
            )
        self._stale = True

    def reset_settings(self) -> None:
        with self.db as db:
            db.execute("DELETE FROM setting")
        self._stale = True
