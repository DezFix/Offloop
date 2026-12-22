"""Настройки: значения по умолчанию и проверка того, что присылает интерфейс."""

from __future__ import annotations

from .audius import GENRES
from .core import TRAITS

ACTIONS = ("toggle", "next", "prev", "wow", "like", "ban")
BLOCKS = ("wow", "recent", "fresh", "pls")

CHOICES = {
    "power": ("min", "mid", "max"),
    "rest": (0, 1, 3, 7, 30),
    "after": ("wow", "loop", "stop"),
    "theme": ("dark", "light", "auto"),
    "hot": ("#ffb84d", "#5fd6a8", "#6db8ff", "#ff8fb1", "#b79cff"),
    "size": ("small", "mid", "big"),
    "first": ("home", "find", "lib"),
    "eq": ("flat", "bass", "voice", "soft"),
}
FLAGS = ("open", "right", "level")
RANGES = {"fade": (0, 12), "vol": (0, 100)}
SOURCES = ("youtube", "audius")
LISTS = {"sources": SOURCES, "hold": TRAITS, "off": tuple(GENRES), "love": tuple(GENRES)}


def defaults() -> dict:
    return {
        "power": "max", "hold": None, "open": False, "rest": 0, "after": "wow", "off": [], "love": [], "sources": ["youtube"],
        "theme": "dark", "hot": "#ffb84d", "size": "mid", "right": True, "first": "home",
        "home": [[b, True] for b in BLOCKS],
        "fade": 4, "level": True, "eq": "flat", "vol": 70,
        "keys": {"toggle": "Space", "next": "KeyN", "prev": "KeyP", "wow": "KeyU", "like": "KeyL", "ban": "KeyX"},
    }


def valid(key: str, value) -> bool:
    if key in CHOICES:
        return not isinstance(value, bool) and value in CHOICES[key]
    if key in FLAGS:
        return isinstance(value, bool)
    if key in RANGES:
        low, high = RANGES[key]
        return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
    if key in LISTS:
        if key == "hold" and value is None:  # нить выбирает приложение
            return True
        if key == "sources" and not value:  # без источников играть нечего
            return False
        return isinstance(value, list) and len(value) <= len(LISTS[key]) and all(v in LISTS[key] for v in value)
    if key == "home":
        return (
            isinstance(value, list)
            and all(isinstance(x, list) and len(x) == 2 and isinstance(x[1], bool) for x in value)
            and sorted(str(x[0]) for x in value) == sorted(BLOCKS)
        )
    if key == "keys":
        return (
            isinstance(value, dict)
            and set(value) == set(ACTIONS)
            and all(isinstance(v, str) and v.isalnum() and len(v) <= 20 for v in value.values())
            and len(set(value.values())) == len(ACTIONS)
        )
    return False


def clean(values: dict) -> dict:
    """Только известные настройки с допустимыми значениями."""
    return {k: v for k, v in values.items() if valid(k, v)}
