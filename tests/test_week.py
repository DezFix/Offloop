"""Подборка недели: новые песни, одна на всю неделю. Без сети."""

from datetime import date

import pytest

from offloop.app import WEEK, create_app
from offloop.db import Store
from offloop.youtube import YouTube
from test_app import HEAD, listen
from test_mixes import Api


@pytest.fixture
def env(tmp_path):
    store, api, day = Store(tmp_path / "t.db"), Api(), [date(2026, 12, 29)]  # вторник
    app = create_app(store, YouTube(api), background=False, today=lambda: day[0])
    store.save_tracks([{"id": f"yt:s{n}", "title": f"Song {n}", "artist": f"Artist {n}", "artist_id": f"yt:a{n:010}", "art": "", "duration": 200, "mood": None, "link": "", "genre": "rock"} for n in range(150)])
    yield app.test_client(), store, api, day
    store.close()


def taste(http, count=8):
    for n in range(count):
        listen(http, f"yt:s{n}")


def get(http):
    return http.get("/api/week").json


def ids(answer):
    return [t["id"] for t in answer["tracks"]]


def test_waits_until_the_taste_is_known(env):
    http, _, _, _ = env
    taste(http, 7)
    assert get(http) == {"day": "2026-12-28", "tracks": [], "heard": []}
    listen(http, "yt:s7")
    assert len(ids(get(http))) == WEEK


def test_same_songs_all_week_and_others_on_monday(env):
    http, store, _, day = env
    taste(http)
    first = ids(get(http))
    assert len(set(first)) == WEEK and not set(first) & store.heard()
    day[0] = date(2027, 1, 3)  # воскресенье: год сменился, неделя та же
    assert ids(get(http)) == first
    day[0] = date(2027, 1, 4)
    answer = get(http)
    assert answer["day"] == "2027-01-04" and len(ids(answer)) == WEEK and not set(ids(answer)) & set(first)


def test_heard_songs_stay_and_are_counted(env):
    http, _, _, _ = env
    taste(http)
    first = ids(get(http))
    listen(http, first[3])
    assert ids(get(http)) == first and get(http)["heard"] == [first[3]]


def test_banned_song_and_artist_leave(env):
    http, _, _, _ = env
    taste(http)
    first = ids(get(http))
    http.put(f"/api/marks/ban/{first[0]}", headers=HEAD)
    http.put(f"/api/artists/yt:a{int(first[1][4:]):010}/ban", json={"name": "x"}, headers=HEAD)
    assert ids(get(http)) == first[2:]
