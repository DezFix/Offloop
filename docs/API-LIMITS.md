# Sources and limits

**English** · [Русский](API-LIMITS.ru.md)

Checked on December 22, 2026. This is an engineer's reading of the rules, not legal advice.

| Source | What we take | Sign-in and key |
|---|---|---|
| YouTube Music | Audio, search, similar songs, artists, covers | not needed |
| [Deezer](https://developers.deezer.com/api) | Album, year, genre | not needed |
| [LRCLIB](https://lrclib.net/docs) | Lyrics | not needed |
| YouTube Data API | Your playlists and liked songs, [optional](GOOGLE.md) | your own key and sign-in |

## YouTube Music

- Search and mixes: [ytmusicapi](https://github.com/sigma67/ytmusicapi). Audio: [yt-dlp](https://github.com/yt-dlp/yt-dlp). Both libraries are unofficial.
- **This goes against the [YouTube Terms](https://www.youtube.com/t/terms).** A temporary block by IP address and complaints about the repository are possible. The account is not used for audio.
- Songs are not saved to disk.
- About one audio request in ten gets a 403 at random, a retry helps.
- yt-dlp warns that working without JavaScript (Deno) is deprecated. For now audio works without it.
- The radio of one song always returns the same list, so we go on searching from the songs we found.
- YouTube may refuse audio to GitHub servers, so the emulator test plays a generated tone instead.

## Deezer and LRCLIB

- Of 6 songs checked, Russian and foreign, both databases found all. MusicBrainz answered for 2, iTunes for 5.
- Answers are kept on the device so as not to ask twice.
- The year is taken from the song, not the album: reissues have a late album date.
- Lyrics belong to their authors. They are shown only inside the app.
