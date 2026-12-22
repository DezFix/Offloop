import pytest

from offloop.info import Info, fits
from offloop.youtube import Offline

SONG = {"title": "Night (feat. B)", "artist": "Кино, B", "duration": 200}


def test_fits_checks_that_it_is_the_same_song():
    assert fits(SONG, "Night", "Kino", 204)  # имя латиницей
    assert fits(SONG, "Ночь", "Кино", 201)
    assert not fits(SONG, "Night", "Someone", 260)
    assert not fits(SONG, "Other", "Other", 200)


def test_facts(monkeypatch):
    i = Info()
    def hit(n, title, artist, seconds):
        return {"id": n, "title": title, "artist": {"name": artist}, "duration": seconds, "album": {"id": f"a{n}"}}

    answers = {"search": {"data": [hit(1, "Night", "Cover", 90), hit(3, "Night", "Kino", 200), hit(2, "Night (2018)", "Kino", 200)]},
               "3": {"release_date": "2018-01-01"}, "2": {"release_date": "1988-01-01"},
               "a2": {"title": "LP", "release_date": "2018-05-05", "genres": {"data": [{"name": "Films"}, {"name": "Metal"}]}}}
    monkeypatch.setattr(i, "_get", lambda url, **p: answers[url.rsplit("/", 1)[1]])
    f = i.facts(SONG)
    assert (f["album"], f["year"], f["genre"]) == ("LP", "1988", "rock")
    answers["search"] = {"data": []}
    assert i.facts(SONG) == {}


def test_lyrics_with_time(monkeypatch):
    i = Info()
    found = [{"trackName": "Night", "artistName": "Kino", "duration": 200, "plainLyrics": "a"},
             {"trackName": "Night", "artistName": "Kino", "duration": 203, "syncedLyrics": "[01:02.50] two\n[00:05.00] one", "plainLyrics": "one"}]
    monkeypatch.setattr(i, "_get", lambda url, **p: found)
    assert i.lyrics(SONG)["lines"] == [[5.0, "one"], [62.5, "two"]]


def test_limit_inside_normal_answer_is_an_error(monkeypatch):
    class Answer:
        def raise_for_status(self): pass
        def json(self): return {"error": {"code": 4, "message": "Quota limit exceeded"}}
    i = Info()
    monkeypatch.setattr(i.http, "get", lambda *a, **k: Answer())
    with pytest.raises(Offline):
        i.facts(SONG)
