"""Копия данных и её объединение с тем, что уже есть.

Из файла: только добавляет, поэтому старой копией можно вернуть случайно удалённое.
При обмене с другим устройством (swap.py) учитываются и удаления: убранное там убирается и здесь.
Ключ Google в копию не попадает.
"""

from __future__ import annotations

import json
import math
import re
import time

from . import __version__
from .db import TRACK_FIELDS, Store

FORMAT = 1
SONG = re.compile(r"yt:[\w-]{1,30}")
WHO = re.compile(r"yt:[\w-]{10,60}")
UID = re.compile(r"[0-9a-f]{32}")


class Foreign(ValueError):
    """Это не копия Offloop."""


def pack(store: Store, settings: dict | None = None) -> dict:
    db = store.db
    rows = lambda sql: [list(r) for r in db.execute(sql)]
    items = {}
    for i in db.execute("SELECT * FROM playlist_item WHERE track LIKE 'yt:%' ORDER BY at, rowid"):
        items.setdefault(i["playlist"], []).append([i["track"], i["at"]])
    remote = {r["playlist"]: r["remote"] for r in db.execute("SELECT * FROM google_list WHERE playlist IS NOT NULL")}
    return {
        "offloop": FORMAT, "version": __version__, "at": time.time(), "settings": settings,
        "since": db.execute("SELECT at FROM info WHERE id='app' AND kind='since'").fetchone()["at"],
        "tracks": rows(f"SELECT {','.join(TRACK_FIELDS)} FROM track WHERE id LIKE 'yt:%' AND "
                       "(id IN (SELECT track FROM play) OR id IN (SELECT track FROM mark) OR id IN (SELECT track FROM playlist_item))"),
        "plays": rows("SELECT track,prev,by,jump,at,heard,value,hidden FROM play WHERE track LIKE 'yt:%' ORDER BY at"),
        "marks": rows("SELECT track,kind,at FROM mark WHERE track LIKE 'yt:%'"),
        "artists": rows("SELECT artist,name,at FROM artist_ban"),
        "playlists": [{"uid": p["uid"], "name": p["name"], "at": p["at"], "named": p["named"], "taste": p["taste"],
                       "remote": remote.get(p["id"]), "items": items.get(p["id"], [])} for p in db.execute("SELECT * FROM playlist ORDER BY id")],
        "gone": rows("SELECT what,key,at FROM gone WHERE what<>'history'"),
    }


# ---------- проверка: файл могли испортить или подменить
def _time(x) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
        raise Foreign("время")
    return min(float(x), time.time())  # часы другого устройства могли спешить


def _text(x, size: int = 500) -> str:
    if not isinstance(x, str):
        raise Foreign("текст")
    return x[:size]


def _track(row) -> dict:
    t = dict(zip(TRACK_FIELDS, row, strict=True))
    if not SONG.fullmatch(_text(t["id"])) or not _text(t["title"]) or not isinstance(t["duration"], int):
        raise Foreign("песня")
    for k in ("artist", "artist_id"):
        t[k] = _text(t[k])
    for k in ("mood", "genre", "art"):
        t[k] = _text(t[k]) if t[k] else None
    t["art"] = t["art"] if (t["art"] or "").startswith("https://") else None
    t["link"] = "https://music.youtube.com/watch?v=" + t["id"][3:]
    return t


def _play(row) -> tuple:
    track, prev, by, jump, at, heard, value, hidden = row
    reasons = json.loads(by)
    if not isinstance(reasons, list) or not all(isinstance(r, str) for r in reasons) or not isinstance(value, (int, float)) or not isinstance(heard, (int, float)):
        raise Foreign("прослушивание")
    return (_text(track), _text(prev) if prev else None, json.dumps(reasons), int(bool(jump)), _time(at), max(0.0, float(heard)), max(-1.0, min(1.0, float(value))), int(bool(hidden)))


def check(data) -> dict:
    """Разобрать копию целиком, прежде чем что-то менять."""
    try:
        if not isinstance(data, dict) or data["offloop"] != FORMAT:
            raise Foreign("формат")
        tracks = {t["id"]: t for t in map(_track, data["tracks"])}
        lists = []
        for p in data["playlists"]:
            if not UID.fullmatch(p["uid"]) or not _text(p["name"], 80).strip():
                raise Foreign("плейлист")
            lists.append({"uid": p["uid"], "name": _text(p["name"], 80).strip(), "at": _time(p["at"]), "named": _time(p["named"]), "taste": int(bool(p.get("taste"))),
                          "remote": p.get("remote") if isinstance(p.get("remote"), str) else None, "items": [(i, _time(at)) for i, at in p["items"] if i in tracks]})
        return {
            "tracks": tracks, "playlists": lists, "since": _time(data["since"]),
            "plays": [p for p in map(_play, data["plays"]) if p[0] in tracks],
            "marks": [(i, k, _time(at)) for i, k, at in data["marks"] if i in tracks and k in ("like", "ban")],
            "artists": [(i, _text(n), _time(at)) for i, n, at in data["artists"] if WHO.fullmatch(i)],
            "gone": [(w, _text(k), _time(at)) for w, k, at in data["gone"] if w in ("mark", "artist", "list", "item")],
            "settings": data.get("settings") if isinstance(data.get("settings"), dict) else {},
        }
    except Foreign:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise Foreign(repr(e)) from e


# ---------- объединение
def merge(store: Store, data: dict, both: bool = False) -> dict:
    """data: из check(). both: обмен, удаления тоже считаются. Возвращает, сколько добавилось."""
    db = store.db
    gone = {(r["what"], r["key"]): r["at"] for r in db.execute("SELECT * FROM gone")} if both else {}
    theirs = {(w, k): at for w, k, at in data["gone"]} if both else {}
    known = {r["id"] for r in db.execute("SELECT id FROM track")}
    store.save_tracks([t for i, t in data["tracks"].items() if i not in known])
    before = store.heard()
    count = {"plays": 0, "songs": 0, "likes": 0, "lists": 0}

    # любимое и запреты раньше прослушиваний: set_mark сбрасывает прежние оценки
    ours = {r["track"]: (r["kind"], r["at"]) for r in db.execute("SELECT * FROM mark")}
    for track, kind, at in sorted(data["marks"], key=lambda m: m[2]):
        if gone.get(("mark", track), -1) >= at or (track in ours and (ours[track][0] == kind or ours[track][1] >= at)):
            continue
        store.set_mark(track, kind, True, at)
        ours[track] = kind, at
        count["likes"] += kind == "like"
    for (what, track), at in theirs.items():
        if what == "mark" and track in ours and ours[track][1] < at:
            store.set_mark(track, ours[track][0], False, at)

    banned = {r["artist"]: r["at"] for r in db.execute("SELECT * FROM artist_ban")}
    for artist, name, at in data["artists"]:
        if artist not in banned and gone.get(("artist", artist), -1) < at:
            store.ban_artist(artist, name, True, at)
            banned[artist] = at
    for (what, artist), at in theirs.items():
        if what == "artist" and banned.get(artist, at) < at:
            store.ban_artist(artist, "", False, at)

    _lists(store, data["playlists"], gone, theirs, count)

    past = {(r["track"], r["at"]): (r["id"], r["heard"]) for r in db.execute("SELECT id,track,at,heard FROM play")}
    cleared = gone.get(("history", ""), -1)
    with db:
        for p in data["plays"]:
            mine = past.get((p[0], p[4]))
            if mine is None and p[4] > cleared:
                past[p[0], p[4]] = db.execute("INSERT INTO play(track,prev,by,jump,at,heard,value,hidden) VALUES(?,?,?,?,?,?,?,?)", p).lastrowid, p[5]
                count["plays"] += 1
            elif mine and p[5] > mine[1]:  # здесь песня ещё играла, а там записана до конца
                db.execute("UPDATE play SET heard=?, value=? WHERE id=?", (p[5], p[6], mine[0]))
        db.execute("UPDATE info SET at=MIN(at,?) WHERE id='app' AND kind='since'", (data["since"],))
    count["songs"] = len(store.heard() - before)
    return count


def _lists(store: Store, lists: list[dict], gone: dict, theirs: dict, count: dict) -> None:
    db = store.db
    remote = {r["remote"]: r["playlist"] for r in db.execute("SELECT * FROM google_list WHERE playlist IS NOT NULL")}
    ours = {p["id"]: dict(p) for p in db.execute("SELECT * FROM playlist ORDER BY id")}
    free = dict(ours)  # каждый наш плейлист может совпасть только с одним
    pairs = []
    for same in (lambda p, o: o["uid"] == p["uid"], lambda p, o: remote.get(p["remote"]) == o["id"], lambda p, o: o["name"].casefold() == p["name"].casefold()):
        for p in lists:
            if not any(p is x for x, _ in pairs) and (mine := next((o for o in free.values() if same(p, o)), None)):
                pairs.append((p, free.pop(mine["id"])))
    paired = {p["uid"]: mine for p, mine in pairs}

    for p in lists:
        mine = paired.get(p["uid"])
        if mine is None:
            newest = max([p["at"], p["named"], *(at for _, at in p["items"])])
            if gone.get(("list", p["uid"]), -1) >= newest:
                continue
            playlist = store.add_playlist(p["name"], uid=p["uid"], at=p["at"], named=p["named"], taste=p["taste"])
            mine = paired[p["uid"]] = {"id": playlist, "uid": p["uid"], "named": p["named"], "name": p["name"]}
            count["lists"] += 1
        elif mine["name"] != p["name"] and mine["named"] < p["named"]:
            store.rename_playlist(mine["id"], p["name"], p["named"])
        have = {r["track"]: r["at"] for r in db.execute("SELECT * FROM playlist_item WHERE playlist=?", (mine["id"],))}
        for track, at in p["items"]:
            if track not in have and gone.get(("item", f"{mine['uid']}|{track}"), -1) < at:
                store.set_item(mine["id"], track, True, at)
        for track, was in have.items():
            if was < (at := theirs.get(("item", f"{p['uid']}|{track}"), -1)):
                store.set_item(mine["id"], track, False, at)
        store.same_list(mine["id"], min(mine["uid"], p["uid"]))  # дальше плейлист узнаётся на обоих устройствах

    for o in free.values():
        at = theirs.get(("list", o["uid"]), -1)
        newest = db.execute("SELECT MAX(at) FROM playlist_item WHERE playlist=?", (o["id"],)).fetchone()[0] or 0
        if at > max(newest, o["named"]):
            store.drop_playlist(o["id"], at)
