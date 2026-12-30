import random
import sqlite3

import pytest

from offloop.app import create_app
from offloop.db import Store
from offloop.youtube import GENRES, Offline, parse

HEAD = {"X-Offloop": "1"}


def raw(i, **extra):
    return {"videoId": f"v{i}", "title": f"Song {i}", "artists": [{"name": f"Artist {i}", "id": f"UC{i}"}],
            "videoType": "MUSIC_VIDEO_TYPE_ATV", "length": "3:20"} | extra


class Tube:
    """YouTube без сети: 40 песен каждого жанра, похожи песни одного жанра."""

    down = False
    closed = "yt:v0"

    def __init__(self):
        self.all = [parse(raw(g * 40 + n), genre) for g, genre in enumerate(GENRES) for n in range(40)]

    def check(self):
        if self.down:
            raise Offline("нет сети")

    def songs_of(self, genre):
        self.check()
        return [t for t in self.all if t["genre"] == genre]

    def explore(self, video):
        self.check()
        n = int(video[1:]) // 40 * 40
        near = [t for t in self.all[n : n + 40] if t["id"] != "yt:" + video]
        return {t["id"]: ({**t, "genre": None}, rank) for rank, t in enumerate(random.Random(video).sample(near, 39))}

    def search(self, text):
        self.check()
        return [t for t in self.all if text in t["title"]]

    def artist(self, channel, lang):
        self.check()
        return {"id": channel, "name": "A", "about": "", "listeners": None, "art": None, "tracks": self.all[:3], "similar": []}

    def works(self, track_id):
        self.check()
        return track_id != self.closed


class Facts:
    calls = 0

    def facts(self, track):
        self.calls += 1
        return {"album": "Night", "year": "1999", "genre": "jazz"}

    def lyrics(self, track):
        return {}


@pytest.fixture
def env(tmp_path):
    store, tube = Store(tmp_path / "t.db"), Tube()
    app = create_app(store, tube, Facts(), background=False)
    yield app.test_client(), store, tube
    store.close()


def listen(http, track, heard=190, **extra):
    p = http.post("/api/plays", json={"track": track, **extra}, headers=HEAD).json["id"]
    http.post(f"/api/plays/{p}/end", json={"heard": heard}, headers=HEAD)


def ask(http, **body):
    return http.post("/api/next", json=body, headers=HEAD)


def test_listening_session_stays_in_style(env):
    http, store, tube = env
    store.save_tracks(tube.all)
    now = http.get("/api/search?q=Song 45").json["tracks"][0]
    seen, styles = [now["id"]], []
    listen(http, now["id"])
    for _ in range(20):
        r = ask(http, now=now["id"], surprise=False).json
        assert r["by"] == ["near"] and r["to"] and r["track"]["id"] not in seen
        now = r["track"]
        styles.append(now["genre"])
        seen.append(now["id"])
        listen(http, now["id"], by=r["by"], jump=True)
    assert set(styles) == {list(GENRES)[1]}
    assert [t["id"] for t in http.get("/api/state").json["history"]] == seen[::-1]


def test_spare_song_ignores_the_skipped_one(env):
    http, _, _ = env
    http.get("/api/search?q=Song")
    listen(http, "yt:v45")
    http.post("/api/plays", json={"track": "yt:v90", "by": ["try"], "jump": True}, headers=HEAD)  # чужой жанр
    r = ask(http, now="yt:v90", surprise=False).json
    assert r["alt"]["track"]["genre"] == list(GENRES)[1] and r["alt"]["track"]["id"] != r["track"]["id"]


def test_surprise_button_gives_another_genre(env):
    http, _, _ = env
    http.get("/api/search?q=Song")
    listen(http, "yt:v45")
    r = ask(http, now="yt:v45", surprise=True).json
    assert r["by"] == ["try"] and r["track"]["genre"] != list(GENRES)[1]


def test_like_ban_and_learning(env):
    http, store, _ = env
    t = ask(http, now=None).json["track"]["id"]
    p = http.post("/api/plays", json={"track": t, "by": ["try"], "jump": True}, headers=HEAD).json["id"]
    http.put(f"/api/marks/like/{t}", headers=HEAD)
    http.post(f"/api/plays/{p}/end", json={"heard": 5}, headers=HEAD)
    assert store.for_algorithm([]).recent[0].value == 1  # сердце важнее пропуска
    assert store.for_algorithm([]).tries[0] > 0.9
    r = http.get("/api/taste").json
    assert r["genres"][0][1] > 0 and len(r["artists"]) == 1
    http.put(f"/api/marks/ban/{t}", headers=HEAD)
    s = http.get("/api/state").json
    assert not s["liked"] and [x["id"] for x in s["banned"]] == [t]
    assert t not in {x.id for x in store.pool()}
    http.delete(f"/api/marks/ban/{t}", headers=HEAD)
    assert t in {x.id for x in store.pool()}


def test_genres_can_be_switched_off(env):
    http, _, _ = env
    http.patch("/api/settings", json={"off": [g for g in GENRES if g != "jazz"]}, headers=HEAD)
    for _ in range(5):
        assert ask(http, now=None).json["track"]["genre"] == "jazz"
    http.patch("/api/settings", json={"off": list(GENRES)}, headers=HEAD)
    assert ask(http, now=None).status_code == 404


def test_offline_is_explained_and_song_is_not_blamed(env):
    http, store, tube = env
    tube.down = True
    r = ask(http, now=None)
    assert (r.status_code, r.json["error"]) == (503, "offline")
    tube.down = False
    t = ask(http, now=None).json["track"]["id"]
    tube.down = True
    assert http.post(f"/api/tracks/{t}/check", headers=HEAD).status_code == 503
    assert t in {x.id for x in store.pool()}
    assert ask(http, now=t).status_code == 200  # из запаса
    tube.down = False
    assert http.post("/api/tracks/yt:v0/check", headers=HEAD).json == {"works": False}
    assert "yt:v0" not in {x.id for x in store.pool()}


def test_facts_are_kept_and_teach_genre(env):
    http, store, _ = env
    store.save_tracks([parse(raw(7000))])
    assert http.get("/api/tracks/yt:v7000/facts").json["album"] == "Night"
    assert store.track("yt:v7000")["genre"] == "jazz" and store.info("yt:v7000", "facts")["year"] == "1999"
    assert http.get("/api/tracks/yt:v7000/lyrics").json == {}
    assert http.get("/api/artists/yt:UC0123456789").json["name"] == "A"
    assert http.get("/api/artists/evil").status_code == 404


def test_old_database_opens_and_hides_removed_source(tmp_path):
    db = sqlite3.connect(tmp_path / "old.db")
    db.executescript("""
      CREATE TABLE track(id TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, artist_id TEXT NOT NULL,
        mood TEXT, tempo REAL, genre TEXT, mode TEXT, plays INTEGER NOT NULL DEFAULT 0, duration INTEGER NOT NULL DEFAULT 0,
        art TEXT, mirrors TEXT, link TEXT, license TEXT, checked REAL NOT NULL, broken INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE near(seed TEXT NOT NULL, track TEXT NOT NULL, PRIMARY KEY(seed, track)) WITHOUT ROWID;
      CREATE TABLE mark(track TEXT NOT NULL, kind TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(track, kind));
      INSERT INTO track(id,title,artist,artist_id,checked) VALUES('audius:a','Old','X','',0),('yt:v1','New','Y','',0);
      INSERT INTO mark VALUES('audius:a','like',1),('yt:v1','like',2);
      INSERT INTO near VALUES('yt:v1','yt:v1');""")
    db.close()
    store = Store(tmp_path / "old.db")
    assert [t["id"] for t in store.marked("like")] == ["yt:v1"] and store.links(["yt:v1"]) == {}
    store.save_tracks([parse(raw(2))])
    assert {t.id for t in store.pool()} == {"yt:v1", "yt:v2"}
    assert all(t == store.core_track(t.id) for t in store.pool())  # все поля на своих местах
    assert store.track("audius:a")["title"] == "Old"  # ничего не удалено
    store.close()


def test_playlists(env):
    http, _, _ = env
    a, b = (t["id"] for t in http.get("/api/search?q=Song 1").json["tracks"][:2])
    pid = http.post("/api/playlists", json={"name": " Вечер "}, headers=HEAD).json["id"]
    assert http.post("/api/playlists", json={"name": " "}, headers=HEAD).status_code == 400
    for t in (b, a, b):
        http.put(f"/api/playlists/{pid}/{t}", headers=HEAD)
    p = http.get("/api/state").json["playlists"][0]
    assert p["name"] == "Вечер" and [t["id"] for t in p["tracks"]] == [b, a]
    http.delete(f"/api/playlists/{pid}/{b}", headers=HEAD)
    assert len(http.get("/api/state").json["playlists"][0]["tracks"]) == 1
    http.delete(f"/api/playlists/{pid}", headers=HEAD)
    assert http.get("/api/state").json["playlists"] == []


def test_settings_reject_nonsense(env):
    http, _, _ = env
    r = http.patch("/api/settings", json={"theme": "light", "fade": 99, "hot": "red;}", "hack": 1, "keys": {}},
                   headers=HEAD).json
    assert r["settings"]["theme"] == "light" and r["ignored"] == ["fade", "hack", "hot", "keys"]
    assert http.post("/api/settings/reset", headers=HEAD).json["settings"]["theme"] == "dark"


def test_other_sites_cannot_control_the_player(env):
    http, _, _ = env
    assert http.post("/api/history/clear").status_code == 403
    assert http.get("/api/state", headers={"Host": "evil.test"}).status_code == 403
    assert http.get("/api/state", headers={"Origin": "https://evil.test"}).status_code == 403
    assert http.get("/api/state", headers={"Origin": "http://localhost"}).status_code == 200


def test_loudness_is_remembered(env):
    http, _, tube = env
    http.get("/api/search?q=Song 1")
    asked = []
    tube.loudness = lambda i: asked.append(i) or -18.0
    for _ in range(2):
        assert http.get("/api/tracks/yt:v1/loudness").json == {"lufs": -18.0}
    assert asked == ["yt:v1"]
    assert http.get("/api/tracks/yt:nope/loudness").status_code == 404


def test_listener_card(env):
    http, store, tube = env
    store.save_tracks(tube.all)
    empty = http.get("/api/taste").json
    assert (empty["kind"], empty["heard"], empty["tries"], empty["decade"]) == ("new", 0, [0, 0], None)
    for n in range(8):
        listen(http, f"yt:v{40 + n}", by=["near"], jump=True)
        http.get(f"/api/tracks/yt:v{40 + n}/facts")
    listen(http, "yt:v90", heard=5, by=["try"], jump=True)
    r = http.get("/api/taste").json
    assert (r["kind"], r["heard"], r["finished"], r["tries"], r["decade"]) == ("loyal", 9, 89, [0, 1], 1990)
    assert 0 < r["share"] < 0.13  # неудачный эксперимент сделал их реже


def test_support_banner_waits_two_weeks(tmp_path):
    path = tmp_path / "t.db"
    store = Store(path)
    state = lambda: create_app(store, Tube(), Facts(), background=False).test_client().get("/api/state").json  # noqa: E731
    assert state()["days"] == 0 and state()["settings"]["thanked"] is False
    with store.db as db:
        db.execute("UPDATE info SET at=at-15*86400 WHERE id='app'")
    store.close()
    store = Store(path)  # после перезапуска счёт продолжается
    store.clear_history()
    assert state()["days"] == 15
    http = create_app(store, Tube(), Facts(), background=False).test_client()
    http.patch("/api/settings", json={"thanked": True}, headers=HEAD)
    assert http.post("/api/settings/reset", headers=HEAD).json["settings"]["thanked"] is True
    store.close()


def test_old_users_are_counted_from_their_first_song(tmp_path):
    store = Store(tmp_path / "t.db")
    store.save_tracks([parse(raw(1))])
    store.add_play("yt:v1", None, [], False)
    with store.db as db:
        db.execute("UPDATE play SET at=at-20*86400")
        db.execute("DELETE FROM info WHERE id='app'")
    store.close()
    store = Store(tmp_path / "t.db")
    assert store.days() == 20
    store.close()


def test_removed_like_is_forgotten_in_old_plays_too(env):
    http, store, _ = env
    first = ask(http).json["track"]["id"]
    listen(http, first)
    http.put(f"/api/marks/like/{first}", headers=HEAD)
    listen(http, first, heard=40)
    http.delete(f"/api/marks/like/{first}", headers=HEAD)
    values = [r["value"] for r in store.db.execute("SELECT value FROM play ORDER BY id")]
    assert values == [0.4, 0]


def test_new_for_you_shows_only_unheard(env):
    http, store, _ = env
    ask(http)
    old = [t.id for t in store.pool()]
    for i in old[:-3]:
        store.add_play(i, None, [], False)
    with store.db as db:
        db.execute("UPDATE play SET at=at-30*86400")
    http.patch("/api/settings", json={"rest": 1}, headers=HEAD)
    shown = {t["id"] for t in http.get("/api/fresh").json["tracks"]}
    assert not shown & set(old[:-3])


def test_deleted_playlist_takes_its_place_along(env):
    http, store, _ = env
    track = ask(http).json["track"]["id"]
    p = store.add_playlist("A")
    store.save_resume(str(p), {"name": "A", "kind": "", "at": track, "tracks": []})
    http.delete(f"/api/playlists/{p}", headers=HEAD)
    assert store.resumes() == []
