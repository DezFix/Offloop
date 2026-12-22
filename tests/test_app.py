import pytest

from offloop.app import create_app
from offloop.audius import GENRES, Offline, parse
from offloop.db import Store

HEAD = {"X-Offloop": "1"}


def raw(i, **extra):
    return {
        "id": f"x{i}", "title": f"Song {i}", "genre": "Jazz", "mood": "Peaceful", "bpm": 100.0, "duration": 200,
        "musical_key": "D minor", "play_count": 5000, "is_streamable": True, "access": {"stream": True},
        "permalink": f"/a/{i}", "license": None, "artwork": None, "user": {"id": f"u{i}", "name": f"Artist {i}"},
    } | extra


class Fake:
    """Audius без сети: по 20 песен на каждый жанр."""

    down = False
    calls = 0

    def __init__(self):
        moods, self.all = ["Peaceful", "Melancholy", "Upbeat", "Gritty"], []
        for g, (family, raws) in enumerate(GENRES.items()):
            for n in range(20):
                i = g * 20 + n
                self.all.append(parse(raw(i, genre=raws[0], mood=moods[i % 4], bpm=70 + (i * 7) % 60)))

    def candidates(self, mood=None, tempo=None, genre=None, offset=None, rng=None):
        self.calls += 1
        if self.down:
            raise Offline("нет сети")
        return [t for t in self.all if (not mood or t["mood"] == mood) and (not genre or t["genre"] == genre)
                and (not tempo or abs(t["tempo"] - tempo) <= 8)]

    def search(self, text):
        return [t for t in self.all if text in t["title"]]

    def works(self, track_id):
        if self.down:
            raise Offline("нет сети")
        return track_id != "audius:x0"

    def stream_url(self, track_id):
        return "https://example.test/" + track_id


@pytest.fixture
def env(tmp_path):
    store, source = Store(tmp_path / "t.db"), Fake()
    store.save_settings({"sources": ["audius"], "rest": 7})
    yield create_app(store, {"audius": source}, background=False).test_client(), store, source
    store.close()


def test_parse_skips_what_is_not_a_playable_song():
    assert parse(raw(1))["mode"] == "minor"
    art = parse(raw(1, artwork={"480x480": "https://a.test/x.jpg", "mirrors": ["https://b.test", "javascript:1"]}))
    assert (art["art"], art["mirrors"]) == ("https://a.test/x.jpg", "https://b.test")
    for bad in ({"genre": "Podcasts"}, {"duration": 3000}, {"is_stream_gated": True}, {"access": {"stream": False}},
                {"is_streamable": False}, {"title": " "}):
        assert parse(raw(1, **bad)) is None
    odd = parse(raw(1, genre="Progressive Rave", mood="Other", bpm=0, musical_key=None))
    assert (odd["genre"], odd["mood"], odd["tempo"], odd["mode"]) == (None, None, None, None)


def test_listening_session(env):
    http, store, source = env
    now = http.post("/api/next", json={"now": None}, headers=HEAD).json["track"]
    seen = [now["id"]]
    for _ in range(25):
        p = http.post("/api/plays", json={"track": now["id"]}, headers=HEAD).json
        http.post(f"/api/plays/{p['id']}/end", json={"heard": 190}, headers=HEAD)
        r = http.post("/api/next", json={"now": now["id"], "hold": ["mood"]}, headers=HEAD).json
        if "mood" in r["by"]:
            assert r["track"]["mood"] == now["mood"]
        else:
            assert r["released"] == ["mood"]
        now = r["track"]
        assert now["id"] not in seen
        seen.append(now["id"])
    s = http.get("/api/state").json
    assert [t["id"] for t in s["history"]] == seen[:-1][::-1]


def test_like_ban_and_learning(env):
    http, store, _ = env
    t = http.post("/api/next", json={"now": None}, headers=HEAD).json["track"]["id"]
    p = http.post("/api/plays", json={"track": t, "prev": None, "by": ["mood"], "jump": True}, headers=HEAD).json["id"]
    http.put(f"/api/marks/like/{t}", headers=HEAD)
    http.post(f"/api/plays/{p}/end", json={"heard": 5}, headers=HEAD)
    assert store.for_algorithm([]).jumps[0][:2] == (("mood",), 1.0)  # сердце важнее пропуска
    http.put(f"/api/marks/ban/{t}", headers=HEAD)
    s = http.get("/api/state").json
    assert not s["liked"] and [x["id"] for x in s["banned"]] == [t]
    assert t not in {x.id for x in store.pool()}
    http.delete(f"/api/marks/ban/{t}", headers=HEAD)
    assert t in {x.id for x in store.pool()}


def test_genres_can_be_switched_off(env):
    http, _, _ = env
    off = [g for g in GENRES if g != "jazz"]
    http.patch("/api/settings", json={"off": off}, headers=HEAD)
    for _ in range(5):
        assert http.post("/api/next", json={"now": None}, headers=HEAD).json["track"]["genre"] == "jazz"
    http.patch("/api/settings", json={"off": list(GENRES)}, headers=HEAD)
    assert http.post("/api/next", json={"now": None}, headers=HEAD).status_code == 404


def test_offline_is_explained_and_song_is_not_blamed(env):
    http, store, source = env
    source.down = True
    r = http.post("/api/next", json={"now": None}, headers=HEAD)
    assert (r.status_code, r.json["error"]) == (503, "offline")
    source.down = False
    t = http.post("/api/next", json={"now": None}, headers=HEAD).json["track"]["id"]
    source.down = True
    assert http.post(f"/api/tracks/{t}/check", headers=HEAD).status_code == 503
    assert t in {x.id for x in store.pool()}
    assert http.post("/api/next", json={"now": t, "hold": ["genre"]}, headers=HEAD).status_code == 200  # из запаса
    source.down = False
    assert http.post("/api/tracks/audius:x0/check", headers=HEAD).json == {"works": False}
    assert "audius:x0" not in {x.id for x in store.pool()}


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
