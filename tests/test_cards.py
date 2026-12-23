"""Страница плейлиста, карточка песни и меню в трее. Без сети и без окна."""

import pytest

from offloop.tray import COMMANDS, clean_menu, script
from test_app import HEAD, env, listen  # noqa: F401


@pytest.fixture
def playlist(env):  # noqa: F811
    http, store, _ = env
    songs = [t["id"] for t in http.get("/api/search?q=Song 1").json["tracks"][:3]]
    return http.post("/api/playlists", json={"name": "Мой", "tracks": songs}, headers=HEAD).json["id"], songs


def test_playlist_is_renamed(env, playlist):  # noqa: F811
    http, _, _ = env
    assert http.patch(f"/api/playlists/{playlist[0]}", json={"name": " Новый "}, headers=HEAD).json == {"name": "Новый"}
    assert http.get("/api/state").json["playlists"][0]["name"] == "Новый"
    assert http.patch(f"/api/playlists/{playlist[0]}", json={"name": " "}, headers=HEAD).status_code == 400


def test_playlist_knows_albums_and_google(env, playlist):  # noqa: F811
    http, store, _ = env
    http.get(f"/api/tracks/{playlist[1][0]}/facts")
    about = http.get(f"/api/playlists/{playlist[0]}/about").json
    assert about == {"albums": {playlist[1][0]: "Night"}, "google": False}
    store.set_google_list("P1", playlist=playlist[0], on=True)
    assert http.get(f"/api/playlists/{playlist[0]}/about").json["google"] is True


def test_similar_songs_are_new_and_not_banned(env, playlist):  # noqa: F811
    http, _, tube = env
    first = http.get(f"/api/playlists/{playlist[0]}/similar").json["tracks"]
    assert len(first) == 6 and not {t["id"] for t in first} & set(playlist[1])
    assert len({t["artist"] for t in first}) == 6 and all(t["to"].startswith("Song") for t in first)
    http.put(f"/api/marks/ban/{first[0]['id']}", headers=HEAD)
    assert first[0]["id"] not in {t["id"] for t in http.get(f"/api/playlists/{playlist[0]}/similar").json["tracks"]}
    near = http.get(f"/api/tracks/{playlist[1][0]}/similar").json["tracks"]
    assert len(near) == 12 and playlist[1][0] not in {t["id"] for t in near}
    assert http.get("/api/playlists/999/similar").json == {"tracks": []}


def test_song_card_counts_real_listens(env, playlist):  # noqa: F811
    http, _, _ = env
    path = f"/api/tracks/{playlist[1][0]}/card"
    assert http.get(path).json == {"plays": 0, "first": None}
    listen(http, playlist[1][0])
    listen(http, playlist[1][0], heard=4)
    r = http.get(path).json
    assert r["plays"] == 1 and r["first"] > 0
    assert http.get("/api/tracks/yt:nothing/card").status_code == 404


def test_tray_menu_takes_only_known_commands(env):  # noqa: F811
    http, _, _ = env
    good = {"song": "A", "hint": "", "menu": [["toggle", "Играть"], ["-", ""], ["quit", "Выйти"]]}
    assert http.put("/api/tray", json=good, headers=HEAD).status_code == 200
    for menu in ([["toggle", "Играть"]], [["wipe", "Стереть"], ["quit", "Выйти"]], "quit", None):
        assert clean_menu({"menu": menu}) is None and http.put("/api/tray", json={"menu": menu}, headers=HEAD).status_code == 400
    assert all(script(c) == f"act(\"{c}\", '')" for c in COMMANDS)
