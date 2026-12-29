"""Главная, жанры и настройки: недослушанное, новые блоки, что уже слушали."""

from offloop.settings import BLOCKS, OLD_HOME, clean, defaults
from test_app import HEAD, env, listen, raw  # noqa: F401
from offloop.youtube import parse


def put(http, **body):
    return http.put("/api/resume", json=body, headers=HEAD)


def test_unfinished_lists_are_remembered(env):  # noqa: F811
    http, store, tube = env
    store.save_tracks(tube.all)
    songs = ["yt:v1", "yt:v2", "yt:v3"]
    for n in range(8):
        assert put(http, id=f"alb-{n}", name="Night", kind="album", at="yt:v2", tracks=songs).status_code == 200
    put(http, id="5", name="Mine", at="yt:v1")
    found = http.get("/api/state").json["resume"]
    assert [r["id"] for r in found] == ["5", "alb-7", "alb-6", "alb-5", "alb-4", "alb-3"]
    assert (found[1]["name"], found[1]["kind"], found[1]["at"], [t["id"] for t in found[1]["tracks"]]) == ("Night", "album", "yt:v2", songs)
    put(http, id="alb-5", name="Night", at="yt:v3", tracks=songs)
    put(http, id="alb-7", at=None)
    assert [r["id"] for r in http.get("/api/state").json["resume"]] == ["alb-5", "5", "alb-6", "alb-4", "alb-3"]
    assert put(http, id="a b", at="x").status_code == 400
    http.post("/api/history/clear", json={}, headers=HEAD)
    assert http.get("/api/state").json["resume"] == []


def test_own_order_of_blocks_survives_the_update():
    assert clean({"home": OLD_HOME})["home"] == defaults()["home"]
    mine = [["pls", True], ["wow", False], ["fresh", False], ["recent", True]]
    home = clean({"home": mine})["home"]
    assert [x for x in home if x in mine] == mine and sorted(x[0] for x in home) == sorted(BLOCKS)
    assert [x[0] for x in home[1:6]] == ["week", "wow", "cont", "mixes", "who"]
    assert clean({"home": home})["home"] == home
    for bad in ("x", [], [["evil", True]], [["wow", True]] * 2, None, [1]):
        assert "home" not in clean({"home": bad})


def test_genre_says_what_was_heard_and_fresh_says_what_it_is_like(env):  # noqa: F811
    http, store, _ = env
    http.get("/api/search?q=Song 4")
    listen(http, "yt:v45")
    r = http.get("/api/search?q=Song 4").json
    assert r["heard"] == ["yt:v45"] and len(r["tracks"]) > 5
    http.post("/api/next", json={"now": "yt:v45"}, headers=HEAD)
    fresh = http.get("/api/fresh").json["tracks"]
    assert fresh and {t["to"] for t in fresh} <= {"Song 45", None} and any(t["to"] for t in fresh)


def test_place_in_song_survives_restart(env):  # noqa: F811
    http, store, tube = env
    store.save_tracks(tube.all)
    spot = lambda **body: http.put("/api/spot", json=body, headers=HEAD).status_code
    saved = lambda: http.get("/api/state").json["spot"]
    assert saved() is None and spot(id="yt:nothing", at=5) == 404
    assert spot(id="yt:v1", at=12) == spot(id="yt:v2", at=73.5) == 200
    assert saved() == {"id": "yt:v2", "at": 73.5}
    assert spot(id="yt:v2", at="x") == spot(id="yt:v2", at=-1) == 404 and saved()["at"] == 73.5
    http.post("/api/history/clear", json={}, headers=HEAD)
    assert saved() is None
