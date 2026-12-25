"""Плейлисты других сервисов по ссылке: названия песен берутся с открытых страниц, без входа.

Скачиваем только страницы, адрес которых собрали сами: из ссылки берутся лишь сервис и номер.
"""

from __future__ import annotations

import json
import re

import requests

from .core import VERSION, Track, artist_names, song_key

PAGE = {"User-Agent": "Mozilla/5.0"}
TIMEOUT = 20
FIRST = 100  # столько песен Spotify и Apple показывают без входа
MOST = 1000

KINDS = (
    ("spotify", re.compile(r"open\.spotify\.com/(?:intl-\w+/)?(?:embed/)?(playlist|album)/([A-Za-z0-9]{22})")),
    ("apple", re.compile(r"music\.apple\.com/([a-z]{2})/((?:playlist|album)/(?:[^/?#\s]+/)?(?:pl\.[\w-]+|\d+))")),
    ("deezer", re.compile(r"deezer\.com/(?:[a-z]{2}/)?(playlist|album)/(\d+)")),
    ("youtube", re.compile(r"(youtube)\.com/(?:playlist|watch)\?(?:[^\s#]*&)?list=([\w-]{10,80})")),
)


class Unknown(Exception):
    """Ссылка не подходит или плейлист закрыт."""


def parse(text: str) -> tuple[str, str, str] | None:
    """Сервис и номер плейлиста из ссылки или текста, который скопировался вместе с ней."""
    for name, form in KINDS:
        if m := form.search(text):
            return name, m[1], m[2]
    return None


def _inside(page: str, mark: str) -> dict:
    found = re.search(rf'<script[^>]*id="{mark}"[^>]*>(.*?)</script>', page, re.S)
    if not found:
        raise Unknown("на странице нет данных")
    return json.loads(found[1])


def _spotify(kind: str, number: str, http) -> tuple[str, list]:
    page = http.get(f"https://open.spotify.com/embed/{kind}/{number}", headers=PAGE, timeout=TIMEOUT)
    e = _inside(page.text, "__NEXT_DATA__")["props"]["pageProps"]["state"]["data"]["entity"]
    return e["name"], [(t["title"], t["subtitle"].replace("\xa0", " "), t["duration"] / 1000) for t in e["trackList"]]


def _apple(country: str, path: str, http) -> tuple[str, list]:
    page = http.get(f"https://music.apple.com/{country}/{path}", headers=PAGE, timeout=TIMEOUT)
    page.encoding = "utf-8"
    sections = _inside(page.text, "serialized-server-data")["data"][0]["data"]["sections"]
    head = next(s["items"][0] for s in sections if s.get("itemKind") == "containerDetailHeaderLockup")
    songs = [t for s in sections if s.get("itemKind") == "trackLockup" for t in s["items"]]

    def who(t):
        return ", ".join(x["title"] for x in t.get("subtitleLinks") or [] if x.get("title")) or t.get("artistName") or owner

    owner = ", ".join(x["title"] for x in head.get("subtitleLinks") or [] if x.get("title"))  # у песен альбома артист не повторяется
    return head["title"], [(t["title"], who(t), (t.get("duration") or 0) / 1000) for t in songs]


def _deezer(kind: str, number: str, http) -> tuple[str, list]:
    about = http.get(f"https://api.deezer.com/{kind}/{number}", timeout=TIMEOUT).json()
    tracks = http.get(f"https://api.deezer.com/{kind}/{number}/tracks", params={"limit": MOST}, timeout=TIMEOUT).json()
    return about["title"], [(t["title"], t["artist"]["name"], t["duration"]) for t in tracks["data"]]


def fetch(service: str, one: str, two: str, http=requests) -> tuple[str, list[tuple[str, str, float]]]:
    """Название плейлиста и песни: (название, артисты, секунды). requests.RequestException: нет связи."""
    try:
        name, songs = {"spotify": _spotify, "apple": _apple, "deezer": _deezer}[service](one, two, http)
        songs = [(str(t).strip(), str(a).strip(), float(s)) for t, a, s in songs if t and a][:MOST]
    except (KeyError, TypeError, IndexError, ValueError, StopIteration, AttributeError) as e:
        if isinstance(e, requests.RequestException):
            raise
        raise Unknown(repr(e)) from e
    if not songs:
        raise Unknown("пусто")
    return str(name)[:80], songs


def best(title: str, artist: str, seconds: float, found: list[dict]) -> dict | None:
    """Та же песня среди найденных: совпали название, хотя бы один артист и примерно длина."""
    want = Track("", title, artist)
    names, key = artist_names(want), song_key(want)[0]

    def close(t: dict) -> bool:
        have = Track("", t["title"], t["artist"])
        other = song_key(have)[0]
        return (bool(names & artist_names(have)) and (key == other or f" {key} " in f" {other} " or f" {other} " in f" {key} ")
                and (not seconds or abs(t["duration"] - seconds) <= 20))

    def order(t: dict):
        name = t["title"]
        # сначала точное название, потом то же без скобок, и только потом похожее
        return name.casefold() != title.casefold(), song_key(Track("", name, t["artist"]))[0] != key, bool(VERSION.search(name)) != bool(VERSION.search(title)), abs(t["duration"] - seconds) if seconds else 0

    return min(filter(close, found), key=order, default=None)
