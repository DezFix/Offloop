"""Настройки: значения по умолчанию и проверка того, что присылает интерфейс."""

from __future__ import annotations

from .youtube import GENRES

ACTIONS = ("toggle", "next", "prev", "wow", "like", "ban")
BLOCKS = ("week", "wow", "cont", "mixes", "who", "fresh", "recent", "pls")
OLD_HOME = [["wow", True], ["recent", True], ["fresh", True], ["pls", True]]  # до 0.3.6

CHOICES = {
    "power": ("auto", "min", "mid", "max"),
    "rest": (0, 1, 3, 7, 30),
    "after": ("wow", "loop", "stop"),
    "theme": ("dark", "light", "auto"),
    "hot": ("logo", "#ffb84d", "#5fd6a8", "#6db8ff", "#ff8fb1", "#b79cff"),
    "size": ("small", "mid", "big"),
    "first": ("home", "find", "lib"),
    "eq": ("flat", "bass", "voice", "soft", "rock", "pop", "dance", "classic", "own"),
    "tray": ("close", "min", "off"),
    "lang": ("auto", "ru", "en"),
    "lowcut": (0, 40, 80, 120, 200),
    "highcut": (0, 16000, 12000, 8000, 5000),
}
FLAGS = ("open", "right", "level", "same", "motion", "eqon", "holidays", "welcomed", "thanked", "updates", "noai")
RANGES = {"fade": (0, 12), "vol": (0, 100), "width": (0, 200)}
BANDS, BAND_MAX = 10, 12  # полосы эквалайзера и предел в децибелах
LISTS = {"off": tuple(GENRES), "love": tuple(GENRES)}


def defaults() -> dict:
    return {
        "power": "auto", "open": False, "rest": 0, "after": "wow", "off": [], "love": [], "holidays": True, "welcomed": False, "thanked": False, "updates": True, "noai": True,
        "theme": "dark", "hot": "logo", "size": "mid", "motion": True, "right": True, "first": "home",
        "home": [[b, True] for b in BLOCKS],
        "fade": 4, "level": True, "same": True, "eq": "flat", "eqon": True, "bands": [0] * BANDS, "lowcut": 0, "highcut": 0, "width": 100, "lang": "auto", "tray": "close", "vol": 70,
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
        return isinstance(value, list) and len(value) <= len(LISTS[key]) and all(v in LISTS[key] for v in value)
    if key == "bands":
        return isinstance(value, list) and len(value) == BANDS and all(type(v) is int and abs(v) <= BAND_MAX for v in value)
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


def grown(home) -> list:
    """Порядок блоков из прошлой версии: подборка недели встаёт перед «Удиви меня», другие новые блоки после, остальное как настроил человек."""
    if home == OLD_HOME:
        return defaults()["home"]
    try:
        names = [x[0] for x in home]
        missing = [[b, True] for b in BLOCKS if b not in names and b != "week"]
        at = names.index("wow")
    except (TypeError, IndexError, KeyError, ValueError):
        return home
    return home[:at] + [["week", True]] * ("week" not in names) + [home[at]] + missing + home[at + 1 :]


def clean(values: dict) -> dict:
    """Только известные настройки с допустимыми значениями."""
    if "home" in values:
        values = values | {"home": grown(values["home"])}
    return {k: v for k, v in values.items() if valid(k, v)}
