"""Страница артиста: альбомы, свежее, похожее, описание без рекламы."""

import pytest

from offloop.app import create_app
from offloop.db import Store
from offloop.youtube import Offline, YouTube, clean, parse
from test_app import Facts, Tube, listen, raw

WHO, ALBUM = "yt:UC0123456789", "MPREb_abcdef"


class Artists(Tube):
    asked = 0

    def artist(self, channel, lang):
        self.asked += 1
        return super().artist(channel, lang) | {"releases": [{"id": ALBUM}]}

    def brief(self, channel):
        self.check()
        n = int(channel[-1])
        return {"songs": f"VL{n}", "near": [{"id": f"yt:UC{i}"} for i in range(1, 6)] if channel == WHO else []}

    def songs(self, playlist):
        self.check()
        n = int(playlist[2:])
        return [t | {"plays": 5} for t in self.all[n * 40 : n * 40 + 10]]

    def album(self, album):
        self.asked += 1
        return {"id": album, "title": "A", "tracks": [parse(raw(9000, length="0:30"), any_length=True)]}


@pytest.fixture
def env(tmp_path):
    store, tube = Store(tmp_path / "t.db"), Artists()
    yield create_app(store, tube, Facts(), background=False).test_client(), store, tube
    store.close()


def test_advertising_leaves_the_description():
    assert clean("🤙 PRE-ORDER NOW 🤙 https://bit.ly/x") == ""
    assert clean("Band from Leeds.\nTickets: https://t.co/x\nmail@band.com") == "Band from Leeds."
    wiki = "Группа из Лидса.\n\nИсточник: Википедия (https://ru.wikipedia.org/x), Creative Commons"
    assert clean(wiki) == wiki
    assert clean("a" * 300 + " https://x.y/z end") == "a" * 300 + " end"
    assert clean(None) == ""


def test_old_cache_is_renewed_but_helps_without_network(env):
    http, store, tube = env
    store.save_info(WHO, "artist", {"name": "Old", "tracks": [], "similar": []})
    tube.down = True
    assert http.get(f"/api/artists/{WHO}").json | {"heard": 0} == {"name": "Old", "tracks": [], "similar": [], "releases": [], "heard": 0}
    tube.down = False
    assert http.get(f"/api/artists/{WHO}").json["releases"] == [{"id": ALBUM}]
    asked = tube.asked
    assert http.get(f"/api/artists/{WHO}").json["name"] == "A" and tube.asked == asked


def test_heard_songs_are_counted_once(env):
    http, store, _ = env
    store.save_tracks([parse(raw(i, artists=[{"name": "A", "id": WHO[3:]}])) for i in (901, 902, 903)])
    for track, heard in (("yt:v901", 100), ("yt:v901", 100), ("yt:v902", 100), ("yt:v903", 5)):
        listen(http, track, heard)
    assert http.get(f"/api/artists/{WHO}").json["heard"] == 2


def test_similar_artists_play_in_turn_and_new_songs_come_first(env):
    http, store, tube = env
    store.save_tracks(tube.all)
    for n in range(40, 46):
        listen(http, f"yt:v{n}")
    found = [int(t["id"][4:]) for t in http.get(f"/api/artists/{WHO}/similar").json["tracks"]]
    assert len(found) == 20 and {n // 40 for n in found} == {1, 2, 3, 4, 5}
    assert not {*found} & {*range(40, 46)}
    assert len({n // 40 for n in found[:5]}) == 5
    tube.down = True
    assert http.get(f"/api/artists/{WHO}/similar").status_code == 503
    assert http.get("/api/artists/evil/similar").status_code == 404


def test_album_opens_once_and_short_songs_stay_out_of_surprises(env):
    http, store, tube = env
    assert len(http.get(f"/api/albums/{ALBUM}").json["tracks"]) == 1
    http.get(f"/api/albums/{ALBUM}")
    assert tube.asked == 1 and http.get("/api/albums/evil").status_code == 404
    assert store.pool() == []
    store.set_mark("yt:v9000", "like", True)
    assert len(store.pool()) == 1


def test_youtube_releases_are_read():
    pics = [{"url": "https://x/a=w60-h60"}]

    class Api:
        def get_artist(self, channel):
            return {"name": "B", "albums": {"results": [{"title": "Old", "browseId": "a1", "year": "2020", "thumbnails": pics}, {"title": "Same", "browseId": "a2", "year": "2025"}]},
                    "singles": {"results": [{"title": "One", "browseId": "s1", "year": "2025"}, {"title": "no id"}]}}

        def get_album(self, album):
            return {"title": "Old", "type": "Album", "year": "2020", "artists": [{"name": "B"}], "thumbnails": pics, "tracks": [raw(1, thumbnails=None, length="0:20"), raw(2, isAvailable=False)]}

    tube = YouTube(Api())
    found = tube.artist("yt:UC1", "en")["releases"]
    assert [(r["id"], r["year"], r["single"]) for r in found] == [("s1", 2025, True), ("a2", 2025, False), ("a1", 2020, False)]
    assert found[2]["art"] == "https://x/a=w480-h480"
    a = tube.album("a1")
    assert (a["title"], a["year"], a["single"], a["artist"]) == ("Old", 2020, False, "B")
    assert [(t["id"], t["art"]) for t in a["tracks"]] == [("yt:v1", "https://x/a=w480-h480")]
