import random
from collections import Counter

import pytest

from offloop.core import (
    ARTIST_GAP, DAY, History, Track, choose_next, choose_thread, difference, rest_days, resting, same, song_key,
)

MOODS = ["calm", "sad", "happy", "energy", "dark", "angry"]
GENRES = ["electro", "rock", "hiphop", "jazz", "folk", "ambient"]


def make_pool(n=1000, artists=300, seed=1):
    r = random.Random(seed)
    return [
        Track(f"t{i}", f"Song {i}", f"A{i % artists}", f"a{i % artists}", r.choice(MOODS), r.uniform(60, 180),
              r.choice(GENRES), r.choice(["major", "minor"]), int(10 ** r.uniform(2, 6)))
        for i in range(n)
    ]


def test_tempo_counts_double_as_same():
    a, b, c = Track("1", "", "", tempo=70), Track("2", "", "", tempo=141), Track("3", "", "", tempo=100)
    assert same(a, b, "tempo") and not same(a, c, "tempo")


def test_unknown_trait_is_never_a_thread():
    a, b = Track("1", "", ""), Track("2", "", "")
    assert not same(a, b, "mood")
    assert difference(a, b) == 0
    full = Track("3", "", "", mood="calm", tempo=90, genre="rock", mode="major")
    poor = Track("4", "", "", genre="jazz")
    rich = Track("5", "", "", mood="sad", tempo=150, genre="jazz", mode="minor")
    assert difference(full, poor) < difference(full, rich)
    assert choose_thread(a, History(), random.Random(1)) == ()


def test_versions_of_one_song_share_a_key():
    a = Track("1", "Night Ferry", "X", "x")
    assert song_key(a) == song_key(Track("2", "Night Ferry (Live) [2024]", "X", "x"))
    assert song_key(a) == song_key(Track("3", "Night Ferry feat. Someone", "X", "x"))
    assert song_key(a) != song_key(Track("4", "Night Ferry", "Y", "y"))


def test_rest_grows_and_respects_minimum():
    assert [rest_days(n, 1) for n in range(7)] == [0, 3, 6, 12, 24, 48, 60]
    assert rest_days(1, 30) == 30
    h = History(now=40 * DAY, plays=[("old", 0), ("new", 39 * DAY)])
    assert resting(h, 7) == {"new"}


@pytest.mark.parametrize("hold", [("mood",), ("tempo",), ("genre",), ("mood", "genre"), ()])
def test_chosen_threads_survive_and_rest_changes(hold):
    pool, rng = make_pool(), random.Random(2)
    now, diffs = pool[0], []
    for _ in range(100):
        c = choose_next(now, pool, History(), hold, rng=rng)
        assert c.by == hold and all(same(now, c.track, h) for h in hold)
        diffs.append(difference(now, c.track, hold))
        now = c.track
    assert sum(diffs) / len(diffs) > 0.8


def test_power_changes_how_different_songs_are():
    pool, mean = make_pool(), {}
    for power in ("min", "mid", "max"):
        rng = random.Random(3)
        mean[power] = sum(
            difference(pool[i], choose_next(pool[i], pool, History(), ("mood",), power, rng=rng).track, ("mood",))
            for i in range(100)) / 100
    assert mean["min"] < 0.35 < mean["mid"] < mean["max"]


def test_thread_is_released_only_when_nothing_fits():
    now = Track("0", "Now", "N", "n", "calm", 90, "rock", "major")
    other = Track("1", "Other", "O", "o", "calm", 170, "jazz", "minor")
    c = choose_next(now, [now, other], History(), ("genre", "mood"))
    assert (c.track, c.by, c.released) == (other, ("mood",), ("genre",))
    assert choose_next(now, [now], History(), ("mood",)) is None


def test_thirty_days_without_loops():
    """1000 песен, 30 дней по 25 песен: ни повторов до срока, ни назойливых артистов."""
    pool, rng, h, now = make_pool(), random.Random(4), History(), None
    last, played, threads = {}, [], []
    for day in range(30):
        for n in range(25):
            h.now = day * DAY + n * 240
            c = choose_next(now, pool, h, None, rest=7, rng=rng)
            assert c is not None
            if c.track.id in last:
                assert h.now - last[c.track.id] >= 7 * DAY
            assert c.track.artist_id not in [t.artist_id for t in played[-ARTIST_GAP:]]
            if now:
                assert not c.released
                threads.append(c.by)
                h.jumps.append((c.by, 0.4, h.now))
            last[c.track.id] = h.now
            played.append(c.track)
            h.plays.append((c.track.id, h.now))
            h.recent = played[-8:]
            now = c.track
    assert max(Counter(t.id for t in played).values()) <= 4
    assert all(len(set(threads[i:i + 4])) > 1 for i in range(len(threads) - 3))


def test_learns_which_thread_works():
    now, rng = make_pool()[0], random.Random(5)
    jumps = [(("mood",), 1.0, 0.0), (("tempo",), -1.0, 0.0), (("genre",), -1.0, 0.0), (("mood",), 1.0, 0.0)] * 8
    picks = Counter(choose_thread(now, History(jumps=jumps), rng)[0] for _ in range(300))
    assert picks["mood"] > 200


def test_two_bad_jumps_make_next_one_softer():
    now, rng = make_pool()[0], random.Random(6)
    h = History(jumps=[(("mood",), -0.3, 0.0), (("tempo",), -0.3, 0.0)])
    assert len(choose_thread(now, h, rng)) == 2


def test_taste_shifts_choice_but_keeps_surprise():
    pool, rng = make_pool(), random.Random(7)
    liked = [(t, 1.0, 0.0) for t in pool if t.genre == "jazz"][:20]
    hated = [(t, -1.0, 0.0) for t in pool if t.genre == "rock"][:20]
    h = History(taste=liked + hated)
    got = Counter(choose_next(pool[i], pool, h, (), rng=rng).track.genre for i in range(200))
    assert got["jazz"] > 2 * got["rock"]
