"""Миксы на темы, подробные жанры и полки медиатеки. Без сети."""

import random
from datetime import date

import pytest

from offloop.app import MIX, create_app
from offloop.core import History, Track, mix
from offloop.db import Store
from offloop.youtube import STYLES, THEMES, YouTube, parse
from test_youtube import HEAD, card, raw


class Api:
    """В каждом разделе три плейлиста, один новогодний. У каждого раздела свои песни."""

    names = ["Commute", "Focus", "Rock", "Metal", "Ukrainian rock", "Polish rock", "Ukrainian folklore"]
    down = False
    asked = 0

    def get_mood_categories(self):
        return {"x": [{"title": t, "params": t} for t in self.names]}

    def _send_request(self, what, body):
        n = self.names.index(body["params"])
        titles = [f"{body['params']} A", "Christmas on the road", f"{body['params']} B"]
        return {"a": [card("list", t, f"VLPL{n}{i}0123456789") for i, t in enumerate(titles)]}

    def get_playlist(self, playlist, limit):
        if self.down:
            raise KeyError("ответ изменился")
        self.asked += 1
        start = int(playlist[2:4]) * 1000
        return {"tracks": [raw(i) for i in range(start, start + 40)]}


@pytest.fixture
def env(tmp_path):
    store, api, day = Store(tmp_path / "t.db"), Api(), [date(2026, 5, 1)]
    app = create_app(store, YouTube(api), background=False, today=lambda: day[0])
    yield app.test_client(), store, api, day
    store.close()


def get(http, theme="road", **body):
    return http.post(f"/api/mix/{theme}", json=body, headers=HEAD)


def ids(answer):
    return [t["id"] for t in answer.json["tracks"]]


def test_mix_lives_a_day_and_changes_on_request(env):
    http, _, api, day = env
    first = ids(get(http))
    assert len(first) == len(set(first)) == MIX
    asked = api.asked
    assert ids(get(http)) == first and api.asked == asked
    assert ids(get(http, again=True)) != first
    second = ids(get(http))
    day[0] = date(2026, 5, 2)
    assert ids(get(http)) != second
    assert get(http, "nonsense").status_code == 404


def test_holiday_lists_stay_out(env):
    http, _, _, _ = env
    assert not {i for i in ids(get(http)) if 1000 <= int(i[4:]) < 2000}


def test_old_mix_plays_without_network(env):
    http, _, api, day = env
    first = ids(get(http))
    api.down, day[0] = True, date(2026, 5, 9)
    assert ids(get(http)) == first
    assert get(http, again=True).status_code == 503 and get(http, "study").status_code == 503


def test_banned_songs_leave_the_mix(env):
    http, _, _, _ = env
    first = ids(get(http))
    http.put(f"/api/marks/ban/{first[0]}", headers=HEAD)
    assert ids(get(http)) == first[1:]


def test_library_orders_mixes_and_finds_artists(env):
    http, store, _, _ = env
    assert http.get("/api/library").json == {"mixes": list(THEMES), "artists": []}
    for theme in ("study", "road", "road"):
        get(http, theme)
    store.save_tracks([parse(raw(i, artists=[{"name": f"Artist {i % 2}, Guest", "id": f"UC{i % 2}" + "x" * 12}])) for i in range(3)])
    for i, heard in ((0, 190), (2, 190), (1, 190), (1, 5)):
        p = http.post("/api/plays", json={"track": f"yt:v{i}"}, headers=HEAD).json["id"]
        http.post(f"/api/plays/{p}/end", json={"heard": heard}, headers=HEAD)
    r = http.get("/api/library").json
    assert r["mixes"][:3] == ["road", "study", "sport"]
    assert [a["name"] for a in r["artists"]] == ["Artist 0", "Artist 1"]
    http.post("/api/history/clear", headers=HEAD, json={})
    assert http.get("/api/library").json == {"mixes": list(THEMES), "artists": []}


def test_mix_becomes_a_playlist(env):
    http, _, _, _ = env
    first = ids(get(http))
    http.post("/api/playlists", json={"name": "Дорога", "tracks": [*first, "yt:unknown"]}, headers=HEAD)
    p = http.get("/api/state").json["playlists"][0]
    assert p["name"] == "Дорога" and [t["id"] for t in p["tracks"]] == first


def test_styles_are_narrower_than_genres(env):
    http, _, _, _ = env
    assert http.get("/api/styles").json == {"local": ["Polish rock"]}  # украинские среди жанров не показываем
    metal = http.get("/api/search?style=metal").json
    assert metal["lists"][0]["title"] == "Metal A" and metal["tracks"][0]["genre"] == "rock"
    local = http.get("/api/search?style=local:Polish rock").json
    assert local["lists"][0]["title"] == "Polish rock A" and local["tracks"][0]["genre"] == "rock"
    assert http.get("/api/search?style=local:Ukrainian rock").json["lists"] == []
    assert http.get("/api/search?style=local:Nonsense").json == {"lists": [], "tracks": [], "heard": []}


def test_mix_follows_taste_and_spreads_artists():
    songs = [Track(f"t{i}", f"Song {i}", f"A{i // 5}", f"A{i // 5}") for i in range(100)] + [Track("r", "Song (Remix)", "Z", "Z")]
    now = 1e9
    history = History(now=now, last={"t0": now}, often={"t0": 1}, rated=[(songs[0], 1.0, now), (songs[5], -1.0, now)])
    for seed in range(20):
        found = mix(songs, history, {}, 7, 10, random.Random(seed))
        who = [t.who for t in found]
        assert len(found) == 10 and who.count("A0") == 2 and "A1" not in who
        assert not {"t0", "r"} & {t.id for t in found}
        assert max(map(who.count, who)) <= 2 and all(a != b for a, b in zip(who, who[1:]))
    tired = History(now=now, last={t.id: now for t in songs}, often={t.id: 1 for t in songs})
    assert len(mix(songs, tired, {}, 0, 10, random.Random(1))) == 10  # всё уже звучало, но микс не пустой


def test_every_theme_and_style_has_a_name():
    from pathlib import Path

    js = (Path(__file__).parent.parent / "offloop/web/app.js").read_text(encoding="utf-8")
    topic, style = js.split("  TOPIC = {")[1].split("};")[0], js.split("  STYLE = {")[1].split("};")[0]
    art = (Path(__file__).parent.parent / "offloop/web/art.js").read_text(encoding="utf-8")
    assert all(f"{t}: [" in topic and f'"m-{t}": ' in art for t in THEMES)
    assert all(f"{s}: [" in style and f'"g-{s}": ' in art for s in STYLES)
