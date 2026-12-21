"""Хранилище Offloop: один файл SQLite, только стандартная библиотека."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from .core import DAY, History, Track

SCHEMA = """
CREATE TABLE IF NOT EXISTS track(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, artist_id TEXT NOT NULL,
  mood TEXT, tempo REAL, genre TEXT, mode TEXT, plays INTEGER NOT NULL DEFAULT 0,
  duration INTEGER NOT NULL DEFAULT 0, art TEXT, mirrors TEXT, link TEXT, license TEXT,
  checked REAL NOT NULL, broken INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS play(
  id INTEGER PRIMARY KEY, track TEXT NOT NULL REFERENCES track(id), prev TEXT, by TEXT NOT NULL DEFAULT '[]',
  jump INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL, heard REAL NOT NULL DEFAULT 0,
  value REAL NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS play_at ON play(at);
CREATE TABLE IF NOT EXISTS mark(
  track TEXT NOT NULL REFERENCES track(id), kind TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(track, kind));
CREATE TABLE IF NOT EXISTS playlist(id INTEGER PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS playlist_item(
  playlist INTEGER NOT NULL REFERENCES playlist(id) ON DELETE CASCADE, track TEXT NOT NULL REFERENCES track(id),
  at REAL NOT NULL, PRIMARY KEY(playlist, track));
CREATE TABLE IF NOT EXISTS setting(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
VERSION = 1

TRACK_FIELDS = "id title artist artist_id mood tempo genre mode plays duration art mirrors link license".split()
CORE_FIELDS = "id title artist artist_id mood tempo genre mode plays".split()


def to_track(row) -> Track:
    return Track(**{k: row[k] for k in CORE_FIELDS})


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._local = threading.local()
        with self.db as db:
            db.executescript(SCHEMA)
            db.execute(f"PRAGMA user_version={VERSION}")

    @property
    def db(self) -> sqlite3.Connection:
        """Своё соединение у каждого потока."""
        if not hasattr(self._local, "db"):
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            self._local.db = db
        return self._local.db

    def close(self) -> None:
        if hasattr(self._local, "db"):
            self._local.db.close()
            del self._local.db

    # ---------- песни
    def save_tracks(self, tracks: list[dict]) -> int:
        now = time.time()
        names = ",".join(TRACK_FIELDS)
        marks = ",".join(":" + f for f in TRACK_FIELDS)
        update = ",".join(f"{f}=excluded.{f}" for f in TRACK_FIELDS[1:])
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

    @staticmethod
    def public(row) -> dict:
        return {k: row[k] for k in TRACK_FIELDS}

    def set_broken(self, track_id: str) -> None:
        with self.db as db:
            db.execute("UPDATE track SET broken=1 WHERE id=?", (track_id,))

    def pool(self, genres_off: list[str] = ()) -> list[Track]:
        """Песни, которые можно предложить."""
        marks = ",".join("?" * len(genres_off))
        rows = self.db.execute(
            f"SELECT * FROM track WHERE broken=0 AND id NOT IN (SELECT track FROM mark WHERE kind='ban') "
            f"AND (genre IS NULL OR genre NOT IN ({marks}))",
            tuple(genres_off),
        )
        return [to_track(r) for r in rows]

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
                "UPDATE play SET value=? WHERE id=(SELECT id FROM play WHERE track=? ORDER BY id DESC LIMIT 1)",
                (value, track),
            )

    def history(self, limit: int = 100) -> list[dict]:
        rows = self.db.execute(
            "SELECT t.*, p.by, p.at AS played FROM play p JOIN track t ON t.id=p.track "
            "WHERE p.hidden=0 ORDER BY p.id DESC LIMIT ?",
            (limit,),
        )
        return [{**self.public(r), "by": json.loads(r["by"]), "at": r["played"]} for r in rows]

    def clear_history(self) -> None:
        """Приложение забывает прослушивания и всё, чему на них научилось."""
        with self.db as db:
            db.execute("DELETE FROM play")

    def for_algorithm(self, love: list[str]) -> History:
        now = time.time()
        rows = self.db.execute(
            "SELECT t.*, p.by, p.jump, p.at AS played, p.value FROM play p JOIN track t ON t.id=p.track "
            "WHERE p.at>? ORDER BY p.id",
            (now - 180 * DAY,),
        ).fetchall()
        liked = self.db.execute(
            "SELECT t.*, m.kind, m.at AS marked FROM mark m JOIN track t ON t.id=m.track"
        ).fetchall()
        return History(
            now=now,
            plays=[(r["id"], r["played"]) for r in rows],
            recent=[to_track(r) for r in rows[-8:]],
            taste=[(to_track(r), r["value"], r["played"]) for r in rows if 0 < abs(r["value"]) < 1]
            + [(to_track(r), 1.0 if r["kind"] == "like" else -1.0, r["marked"]) for r in liked],
            jumps=[(tuple(json.loads(r["by"])), r["value"], r["played"]) for r in rows if r["jump"]][-200:],
            love=frozenset(love),
        )

    # ---------- любимое и запреты
    def set_mark(self, track: str, kind: str, on: bool) -> None:
        with self.db as db:
            if on:
                other = "ban" if kind == "like" else "like"
                db.execute("DELETE FROM mark WHERE track=? AND kind=?", (track, other))
                db.execute("INSERT OR IGNORE INTO mark VALUES(?,?,?)", (track, kind, time.time()))
            else:
                db.execute("DELETE FROM mark WHERE track=? AND kind=?", (track, kind))

    def marked(self, kind: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT t.* FROM mark m JOIN track t ON t.id=m.track WHERE m.kind=? ORDER BY m.at DESC", (kind,)
        )
        return [self.public(r) for r in rows]

    # ---------- плейлисты
    def playlists(self) -> list[dict]:
        lists = [dict(r) | {"tracks": []} for r in self.db.execute("SELECT id,name FROM playlist ORDER BY id")]
        by_id = {p["id"]: p for p in lists}
        for r in self.db.execute(
            "SELECT i.playlist, t.* FROM playlist_item i JOIN track t ON t.id=i.track ORDER BY i.at, i.rowid"
        ):
            by_id[r["playlist"]]["tracks"].append(self.public(r))
        return lists

    def add_playlist(self, name: str) -> int:
        with self.db as db:
            return db.execute("INSERT INTO playlist(name,at) VALUES(?,?)", (name, time.time())).lastrowid

    def drop_playlist(self, playlist: int) -> None:
        with self.db as db:
            db.execute("DELETE FROM playlist WHERE id=?", (playlist,))

    def set_item(self, playlist: int, track: str, on: bool) -> None:
        with self.db as db:
            if on:
                db.execute("INSERT OR IGNORE INTO playlist_item VALUES(?,?,?)", (playlist, track, time.time()))
            else:
                db.execute("DELETE FROM playlist_item WHERE playlist=? AND track=?", (playlist, track))

    # ---------- настройки
    def settings(self) -> dict:
        return {r["key"]: json.loads(r["value"]) for r in self.db.execute("SELECT * FROM setting")}

    def save_settings(self, values: dict) -> None:
        with self.db as db:
            db.executemany(
                "INSERT INTO setting VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                [(k, json.dumps(v)) for k, v in values.items()],
            )

    def reset_settings(self) -> None:
        with self.db as db:
            db.execute("DELETE FROM setting")
