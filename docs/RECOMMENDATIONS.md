# How the next song is chosen

**English** · [Русский](RECOMMENDATIONS.ru.md)

Version 0.3. The old "difference algorithm" is gone: it jumped between styles.

1. **Anchor.** The next song is similar not just to the last one but to the whole session. A song you started yourself sets the tone. Skipped songs push away. After a break of 6 hours, liked songs become the anchor.
2. **Similarity** comes from YouTube Music radio: the higher in the list, the closer.
3. **Taste.** Finished +0.4, liked +1, skipped in the first 30 seconds -0.3, banned -1. A reaction affects the artist, the genre and neighboring songs, and halves in 45 days.
4. **Experiment.** Only similar songs for the first 8 reactions. Then sometimes a song of another genre: rarely 5%, sometimes 13%, often 28%. **Auto** (the default): from 4 to 35%, depending on reactions to past experiments. Good experiments become more frequent and bad ones rarer. They never come in a row or right after a skip.
5. **Spare song.** The server prepares a second song at once, in case the current one is skipped.
6. **No repeats.** Played songs do not come back (the period can be changed), an artist rests for 8 songs.
7. **Holidays.** Songs come from YouTube Music playlists found with the queries in `youtube.py`. Those that are in several playlists play more often. A repeat happens only when all have played. Listening does not affect taste, and New Year and Halloween songs do not get into the usual selection.
8. **Discoveries.** "Little-known": artists similar to your favorites with up to 500 thousand listeners a month, 3 songs each. If there are only stars nearby, we go one step further. "New": this year's singles from favorite and similar artists, plus the general page of new releases if there are not enough. Songs play in a row without repeats, and reactions count towards taste. General new releases get into the usual selection only if you liked them.
9. **Who not to play.** A blocked artist does not get into the selection, mixes or holidays, even as a guest. AI music is recognized by open lists: a rare name is enough, for a short one the song has to match too, and artists you have liked songs of are not affected. Search, your own playlists and songs you start yourself are not limited.
10. **An imported playlist** marked "Use it to learn my taste" works as weak likes (+0.4) until its songs get a reaction.
11. **Weekly picks.** 30 songs you have not heard, closest to your taste, one per artist. They are chosen once a week after the first 8 reactions. Songs from the last 8 weeks do not come back, even if you did not play them.

Code: `offloop/core.py`, blocks: `Store.barred` in `offloop/db.py` and `offloop/ailist.py`, holidays: `offloop/holidays.py`, discoveries: `offloop/finds.py`.
