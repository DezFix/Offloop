"""Запрет артиста, музыка ИИ, перенос плейлистов и запасные способы получить звук."""

import hashlib
import io
import sys
import zipfile

import pytest
import requests

from offloop import ailist, links
from offloop.app import create_app
from offloop.db import Store
from offloop.engine import Engine, Finder
from offloop.youtube import SPARE, Gone, Offline, YouTube, parse
from test_app import HEAD, Tube, ask, env, listen, raw  # noqa: F401


def by(i, *artists, title=None):
    return parse(raw(i, artists=[{"name": n, "id": c} for n, c in artists], **({"title": title} if title else {})))


BAD, GOOD = ("Bad, The Band", "UCbad0123456"), ("Good", "UCgood012345")


def test_banned_artist_is_not_picked_but_can_be_found(env):  # noqa: F811
    http, store, tube = env
    songs = [by(9001, BAD), by(9002, GOOD, BAD), by(9003, GOOD), by(9004, ("Bad", "UCother01234"))]
    store.save_tracks(songs)
    r = http.put("/api/artists/yt:UCbad0123456/ban", headers=HEAD).json
    assert r["barred"] == [{"id": "yt:UCbad0123456", "name": "Bad, The Band"}] == http.get("/api/state").json["barred"]
    pool = {t.id for t in store.pool()}
    assert pool & {s["id"] for s in songs} == {"yt:v9003", "yt:v9004"}  # тёзка и совместные песни других остались
    assert [t["id"] for t in store.playable(["yt:v9001"])] == ["yt:v9001"] and not store.playable(["yt:v9001"], auto=True)
    listen(http, "yt:v9001")
    http.put("/api/marks/like/yt:v9001", headers=HEAD)
    assert "yt:v9001" not in store.favourites(5)
    http.delete("/api/artists/yt:UCbad0123456/ban", headers=HEAD)
    assert {"yt:v9001", "yt:v9002"} <= {t.id for t in store.pool()} and http.get("/api/state").json["barred"] == []
    assert http.put("/api/artists/evil/ban", headers=HEAD).status_code == 404


class Page:
    def __init__(self, data, code=200):
        self.data, self.status_code, self.text = data, code, data if isinstance(data, str) else ""
        self.content = data if isinstance(data, bytes) else b""

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.HTTPError(str(self.status_code))


class Web:
    def __init__(self, **pages):
        self.pages, self.asked = pages, []

    def get(self, url, **_):
        self.asked.append(url)
        for part, data in self.pages.items():
            if part in url:
                return data if isinstance(data, Page) else Page(data)
        raise requests.ConnectionError(url)


AI = {"artists": [{"name": f"Robot Singer {i}", "tracks": []} for i in range(600)] + [{"name": "Aurora", "tracks": [{"title": "Neon Rain (Remix)"}]}]}


def test_ai_music_is_filtered_by_name_or_song(tmp_path):
    store, tube, web = Store(tmp_path / "t.db"), Tube(), Web(loved=AI)
    http = create_app(store, tube, background=False, web_http=web).test_client()
    found = ailist.fetch(web)
    assert "aurora" not in found["names"] and "aurora|neon rain remix" in found["songs"]
    store.save_tracks([by(1, ("Robot Singer 7", "UCa")), by(2, ("AURORA", "UCb"), title="Runaway"), by(3, ("Aurora", "UCc"), title="Neon Rain [Remix]"), by(4, ("Robot Singer 8", "UCd"))])
    assert len(store.pool()) == 4
    store.save_ai(found)
    assert {t.id for t in store.pool()} == {"yt:v2"}
    store.set_mark("yt:v4", "like", True)  # понравился: не прячем
    assert {t.id for t in store.pool()} == {"yt:v2", "yt:v4"}
    http.patch("/api/settings", json={"noai": False}, headers=HEAD)
    assert len(store.pool()) == 4
    assert ailist.fetch(Web(loved={"artists": []})) is None and ailist.fetch(Web(loved={"x": 1}, soul=[1])) is None
    store.close()


SPOTIFY = '<script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"state":{"data":{"entity":{"name":"Hits","trackList":[%s]}}}}}}</script>'


def line(title, artist, sec=200):
    return f'{{"title":"{title}","subtitle":"{artist}","duration":{sec * 1000}}}'


def test_playlist_comes_from_a_link_and_teaches_taste(tmp_path):
    store, tube = Store(tmp_path / "t.db"), Tube()
    page = SPOTIFY % ",".join([line("Song 5", "Artist 5"), line("Song 50", "Artist 50"), line("Song 7", "Someone Else"), line("Nothing", "Nobody")])
    web = Web(**{"open.spotify.com/embed/playlist/": page})
    tube.search = lambda text: [t for t in tube.all if text.split(" ", 2)[-1] == t["title"]]
    http = create_app(store, tube, background=False, web_http=web).test_client()
    link = "Послушай https://open.spotify.com/intl-de/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc"
    r = http.post("/api/import", json={"url": link}, headers=HEAD).json
    assert (r["name"], r["done"], r["total"], r["missed"], r["busy"], r["error"]) == ("Hits", 4, 4, ["Someone Else - Song 7", "Nobody - Nothing"], False, "")
    assert web.asked == ["https://open.spotify.com/embed/playlist/37i9dQZF1DXcBWIGoYBM5M"]
    assert [t["id"] for t in store.playlists()[0]["tracks"]] == ["yt:v5", "yt:v50"]
    history = store.for_algorithm([])
    assert {t.id for t, v, _ in history.rated if v == 0.4} == {"yt:v5", "yt:v50"} == set(history.last) == set(store.favourites(9))
    assert ask(http, now=None, surprise=False).json["track"]["id"] not in history.last
    assert http.get("/api/import").json["playlist"] == r["playlist"]
    http.post("/api/import", json={"url": link, "taste": False}, headers=HEAD)
    store.drop_playlist(r["playlist"])
    assert not store.for_algorithm([]).rated
    store.close()


def test_import_explains_what_went_wrong(tmp_path):
    store, tube = Store(tmp_path / "t.db"), Tube()
    web = Web(**{"embed/playlist": "<html></html>"})
    http = create_app(store, tube, background=False, web_http=web).test_client()
    go = lambda url: http.post("/api/import", json={"url": url}, headers=HEAD)
    assert go("https://evil.example/playlist/37i9dQZF1DXcBWIGoYBM5M").status_code == 400 and not web.asked
    assert "доступен" in go("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M").json["error"]
    assert "интернет" in go("https://www.deezer.com/en/playlist/123").json["error"]
    web.pages = {"embed/playlist": SPOTIFY % line("Song 5", "Artist 5")}
    tube.down = True
    assert "интернет" in go("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M").json["error"]
    assert not store.playlists() and not http.get("/api/import").json["busy"]
    store.close()


def test_links_and_the_same_song():
    assert links.parse("https://music.apple.com/us/playlist/top-100/pl.d25f5d1181894928af76c85c967f8f31?l=ru") == ("apple", "us", "playlist/top-100/pl.d25f5d1181894928af76c85c967f8f31")
    assert links.parse("https://music.youtube.com/playlist?list=PLabcdefghijk&si=1") == ("youtube", "youtube", "PLabcdefghijk")
    assert links.parse("https://www.deezer.com/en/album/302127")[1:] == ("album", "302127") and links.parse("просто текст") is None
    live, album, long = by(1, GOOD, title="Dream (Live)"), by(2, GOOD, title="Dream"), by(3, GOOD, title="Dream", ) | {"duration": 400}
    assert links.best("Dream (feat. X)", "GOOD", 201, [live, long, album]) is album
    other = by(4, GOOD, title="Dream Beats / Gabrielle")
    assert links.best("Dream", "Good", 200, [other, album]) is album and links.best("Dream", "Good", 200, [other]) is other
    assert links.best("Dream", "Кто-то", 200, [album]) is None and links.best("Other", "Good", 200, [album]) is None


# ---------- звук
def wheel(version, body="class YoutubeDL:\n    def __init__(self, o): pass\n    def __enter__(self): return self\n    def __exit__(self, *_): pass\n    def get_info_extractor(self, name): pass\n"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("yt_dlp/__init__.py", body)
        z.writestr("yt_dlp/version.py", f'__version__ = "{version}"')
    return data.getvalue()


def pypi(data, version, sha=None, url="https://files.pythonhosted.org/packages/x.whl"):
    file = {"filename": f"yt_dlp-{version}-py3-none-any.whl", "url": url, "size": len(data), "digests": {"sha256": sha or hashlib.sha256(data).hexdigest()}}
    return Web(**{"pypi.org": {"urls": [file]}, "files.pythonhosted.org": Page(data)})


@pytest.fixture
def clean_engine():
    modules, path = {n: m for n, m in sys.modules.items() if n.startswith("yt_dlp")}, list(sys.meta_path)
    yield
    for n in [n for n in sys.modules if n.startswith("yt_dlp")]:
        del sys.modules[n]
    sys.modules.update(modules)
    sys.meta_path[:] = path


def test_fresh_library_is_taken_only_when_it_is_newer_and_whole(tmp_path, clean_engine):
    data = wheel("2099.01.02")
    own = Engine.version()
    for web in (pypi(wheel("2020.01.01"), "2020.01.01"), pypi(data, "2099.01.02", sha="0" * 64), pypi(data, "2099.01.02", url="https://evil.example/x.whl"), Web()):
        assert not Engine(tmp_path, web).renew() and Engine.version() == own
    assert not Engine(tmp_path, pypi(data, "2099.01.02"), allowed=lambda: False).renew()
    broken = wheel("2099.01.01", "raise RuntimeError('сломана')")
    assert not Engine(tmp_path, pypi(broken, "2099.01.01")).renew() and Engine.version() == own
    engine = Engine(tmp_path, pypi(data, "2099.01.02"))
    assert engine.renew() and Engine.version() == "2099.01.02" and not engine.renew()  # второй раз не раньше чем через шесть часов


def test_downloaded_library_works_after_restart(tmp_path, clean_engine):
    (tmp_path / "engine").mkdir()
    for v in ("2020.01.01", "2099.01.02"):
        (tmp_path / "engine" / f"yt_dlp-{v}-py3-none-any.whl").write_bytes(wheel(v))
    with Engine(tmp_path, Web()).using():
        assert Engine.version() == "2099.01.02" and sum(isinstance(f, Finder) for f in sys.meta_path) == 1
    assert [f.name[7:11] for f in (tmp_path / "engine").glob("*.whl")] == ["2099"]


class Ways(YouTube):
    """Какие способы получить звук работают."""

    def __init__(self, tmp_path, works, fresh=False):
        super().__init__(engine=Engine(tmp_path, Web()))
        self.works_with, self.asked, self.fresh = works, [], fresh
        self.engine.renew = self.renew

    def renew(self):
        self.asked.append("renew")
        self.works_with = self.works_with | ({"usual"} if self.fresh else set())
        return self.fresh

    def _read(self, video, more):
        way = "spare" if more == SPARE else "usual"
        self.asked.append(way)
        if way not in self.works_with:
            raise Offline(self.why)
        return {"url": way, "headers": {}, "mime": "audio/mp4"}

    why = "Requested format is not available"


def test_sound_has_other_ways(tmp_path):
    assert Ways(tmp_path, {"usual"}).sound("yt:a")["url"] == "usual"
    y = Ways(tmp_path, {"spare"})
    assert y.sound("yt:a")["url"] == "spare" and y.asked == ["usual", "spare"]
    y = Ways(tmp_path, set(), fresh=True)
    assert y.sound("yt:a")["url"] == "usual" and y.asked == ["usual", "spare", "renew", "usual"]
    y = Ways(tmp_path, set())
    with pytest.raises(Offline):
        y.sound("yt:a")
    y = Ways(tmp_path, {"spare"})
    y.why = "Unable to download API page: timed out"
    with pytest.raises(Offline):
        y.sound("yt:a")
    assert y.asked == ["usual"]  # нет связи: другие способы не помогут


def test_constant_refusal_switches_the_way(tmp_path, monkeypatch):
    monkeypatch.setattr("offloop.youtube.time.sleep", lambda _: None)
    y = Ways(tmp_path, {"usual", "spare"})

    class Http:
        def get(self, url, **_):
            r = requests.Response()
            r.status_code, r._content = (206, b"music") if url == "spare" else (403, b"")
            r.headers["Content-Range"] = "bytes 0-4/5"
            return r

    y.http = Http()
    assert y.chunk("yt:a", 0)[0] == b"music" and y.asked[-1] == "spare"


def test_closed_song_is_not_a_reason_to_search_other_ways(tmp_path):
    y = Ways(tmp_path, set())
    y._read = lambda *_: (_ for _ in ()).throw(Gone("private"))
    with pytest.raises(Gone):
        y.sound("yt:a")
