"""YouTube Music без сети: подделаны ответы библиотеки и сервера звука."""

import random

import pytest

from offloop import youtube
from offloop.app import create_app
from offloop.audius import Offline
from offloop.db import Store
from offloop.youtube import Gone, YouTube, parse, parse_lists

HEAD = {"X-Offloop": "1"}
SOUND = bytes(range(256)) * 10000  # 2,5 МБ


def raw(i, **extra):
    return {"videoId": f"v{i}", "title": f"Song {i}", "artists": [{"name": f"Artist {i}", "id": f"UC{i}"}],
            "videoType": "MUSIC_VIDEO_TYPE_ATV", "length": "3:20",
            "thumbnail": [{"url": "https://yt3.googleusercontent.com/x=w60-h60-l90-rj"}]} | extra


def card(kind, name, target):
    run = {"text": name}
    if target:
        run["navigationEndpoint"] = {"browseEndpoint": {"browseId": target}}
    return {"musicTwoRowItemRenderer": {"title": {"runs": [run]}, "kind": kind}}


class Api:
    """Радио песни n всегда одно и то же: следующие 30 номеров, как у настоящего YouTube."""

    down = False

    def search(self, text, filter, limit):
        return [raw(1, title="Hit (Remix)"), raw(2, title="Hit"), raw(3, title="Hit (Cover)"), raw(4, title="Hit 2")]

    def get_watch_playlist(self, video, radio, limit):
        if self.down:
            raise KeyError("ответ изменился")
        n = int(video[1:])
        return {"tracks": [raw(i) for i in range(n, n + 31)]}

    def get_mood_categories(self):
        return {"Genres": [{"title": t, "params": t} for t in ("Rock", "Ukrainian rock", "Jazz", "Pop")]}

    def _send_request(self, what, body):
        return {"a": [card("clip", "Клип", None), card("list", body["params"] + " hits", "VLPL" + body["params"].replace(" ", "") + "0123456789")]}

    def get_playlist(self, playlist, limit):
        start = {"PLR": 1000, "PLU": 2000, "PLJ": 3000, "PLP": 4000}[playlist[:3]]
        return {"tracks": [raw(i) for i in range(start, start + 40)]}


class Answer:
    def __init__(self, code, content=b"", total=0, start=0):
        self.status_code, self.content = code, content
        self.headers = {"Content-Range": f"bytes {start}-{start + len(content) - 1}/{total}"} if code == 206 else {}


class Http:
    """Сервер звука. refuse: сколько раз подряд ответить 403."""

    refuse = 0

    def get(self, url, headers, timeout):
        if self.refuse:
            self.refuse -= 1
            return Answer(403)
        a, b = map(int, headers["Range"][6:].split("-"))
        return Answer(206, SOUND[a : b + 1], len(SOUND), a) if a < len(SOUND) else Answer(416)


@pytest.fixture
def tube(monkeypatch):
    y = YouTube(Api())
    y.http, y.found = Http(), []
    monkeypatch.setattr(y, "_extract", lambda v: y.found.append(v) or {"url": "https://x.test", "headers": {}, "mime": "audio/mp4"})
    monkeypatch.setattr(youtube.time, "sleep", lambda s: None)
    return y


@pytest.fixture
def env(tmp_path, tube):
    store = Store(tmp_path / "t.db")
    yield create_app(store, {"youtube": tube}, background=False).test_client(), store, tube
    store.close()


def listen(http, track, heard=190):
    p = http.post("/api/plays", json={"track": track}, headers=HEAD).json["id"]
    http.post(f"/api/plays/{p}/end", json={"heard": heard}, headers=HEAD)


def test_parse_takes_only_songs():
    t = parse(raw(1), "rock")
    assert (t["id"], t["duration"], t["genre"]) == ("yt:v1", 200, "rock")
    assert t["art"].endswith("=w480-h480-l90-rj")
    for bad in ({"videoType": "MUSIC_VIDEO_TYPE_UGC"}, {"length": "59:00"}, {"length": None}, {"artists": []},
                {"isAvailable": False}, {"videoId": None}):
        assert parse(raw(1, **bad)) is None


def test_official_clip_becomes_a_song():
    clip = {"videoType": "MUSIC_VIDEO_TYPE_OMV"}
    assert parse(raw(1, title="Artist 1 - Human (Official HD Video)", **clip))["title"] == "Human"
    assert parse(raw(1, title="Human (Acoustic)", **clip))["title"] == "Human (Acoustic)"


def test_search_puts_originals_first(tube):
    assert [t["title"] for t in tube.search("hit")] == ["Hit", "Hit 2", "Hit (Remix)", "Hit (Cover)"]
    assert tube.search("hit remix")[0]["title"] == "Hit (Remix)"


def test_lists_survive_clips_and_include_local_sections(tube):
    assert [p["title"] for p in parse_lists({"x": [card("clip", "Клип", None), card("list", "A", "VLPL1")]})] == ["A"]
    assert [p["title"] for p in tube.genre_lists("rock")] == ["Rock hits", "Ukrainian rock hits"]


def test_explore_goes_beyond_the_same_radio(tube):
    first = {t["id"] for t in tube.radio("v0")}
    assert first == {t["id"] for t in tube.radio("v0")}
    found = {t["id"] for t in tube.explore("v0", random.Random(1))}
    assert found > first and "yt:v0" not in found


def test_nothing_repeats_and_songs_stay_similar(env):
    http, store, _ = env
    now = http.get("/api/search?q=hit").json["tracks"][0]["id"]
    seen, near = [now], 0
    for _ in range(60):
        listen(http, now)
        r = http.post("/api/next", json={"now": now}, headers=HEAD).json
        near += "near" in r["by"]
        if "near" in r["by"]:
            assert r["track"]["id"] in store.near(now)
        now = r["track"]["id"]
        assert now not in seen
        seen.append(now)
    assert near > 30


def test_radio_does_not_erase_genre_and_genre_is_guessed(env):
    _, store, _ = env
    store.save_tracks([parse(raw(i), "rock") for i in range(1, 6)] + [parse(raw(0))])
    store.save_tracks([parse(raw(1))])
    assert store.track("yt:v1")["genre"] == "rock"
    store.save_near("yt:v0", [f"yt:v{i}" for i in range(1, 6)])
    assert store.track("yt:v0")["genre"] == "rock"


def test_genre_page_and_its_playlists(env):
    http, _, _ = env
    r = http.get("/api/search?genre=rock").json
    assert [p["title"] for p in r["lists"]] == ["Rock hits", "Ukrainian rock hits"]
    assert [t["id"] for t in r["tracks"][:3]] == ["yt:v1000", "yt:v2000", "yt:v1001"]
    one = http.get(f"/api/search?genre=rock&list={r['lists'][1]['id']}").json["tracks"]
    assert one[0]["id"] == "yt:v2000" and one[0]["genre"] == "rock"


def test_sound_with_ranges(env):
    http, _, _ = env
    http.get("/api/search?q=hit")
    r = http.get("/api/stream/yt:v2", headers={"Range": "bytes=0-"})
    assert (r.status_code, r.data == SOUND, r.headers["Content-Range"]) == (206, True, f"bytes 0-{len(SOUND) - 1}/{len(SOUND)}")
    r = http.get("/api/stream/yt:v2", headers={"Range": "bytes=2000000-2000009"})
    assert r.data == SOUND[2000000:2000010] and r.headers["Content-Length"] == "10"
    assert http.get("/api/stream/yt:v2").status_code == 200
    assert http.get("/api/stream/yt:v2", headers={"Range": f"bytes={len(SOUND)}-"}).status_code == 416
    assert http.get("/api/stream/yt:nope").status_code == 404


def test_random_refusal_is_retried_with_a_new_address(tube):
    tube.http.refuse = 1
    assert tube.chunk("yt:v1", 0, 9)[0] == SOUND[:10] and len(tube.found) == 1
    tube.http.refuse = 2
    assert tube.chunk("yt:v1", 0, 9)[0] == SOUND[:10] and len(tube.found) == 2
    tube.http.refuse = 99
    with pytest.raises(Offline):
        tube.chunk("yt:v1", 0, 9)


def test_only_a_closed_song_is_blamed(env, monkeypatch):
    http, store, tube = env
    http.get("/api/search?q=hit")

    def fail(error):
        def extract(video):
            raise error
        monkeypatch.setattr(tube, "_extract", extract)

    fail(Offline("нет сети"))
    assert http.post("/api/tracks/yt:v2/check", headers=HEAD).status_code == 503
    fail(Gone("удалено"))
    assert http.get("/api/stream/yt:v2").status_code == 404
    assert http.post("/api/tracks/yt:v2/check", headers=HEAD).json == {"works": False}
    assert "yt:v2" not in {t.id for t in store.pool()}


def test_offline_uses_what_is_already_found(env):
    http, _, tube = env
    http.get("/api/search?genre=rock")
    tube._api.down = True
    listen(http, "yt:v1000")
    assert http.post("/api/next", json={"now": "yt:v1000"}, headers=HEAD).status_code == 200


def test_sources_setting(env):
    http, store, _ = env
    r = http.patch("/api/settings", json={"sources": []}, headers=HEAD).json
    assert r["ignored"] == ["sources"] and r["settings"]["sources"] == ["youtube"]
    store.save_tracks([{**parse(raw(9)), "id": "audius:a"}])
    assert "audius:a" not in {t.id for t in store.pool([], ["youtube"])}
    assert "audius:a" in {t.id for t in store.pool([], ["youtube", "audius"])}
