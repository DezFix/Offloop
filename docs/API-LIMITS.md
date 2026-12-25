# Sources and limits

**English** · [Русский](API-LIMITS.ru.md)

Checked on December 22, 2026. This is an engineer's reading of the rules, not legal advice.

| Source | What we take | Sign-in and key |
|---|---|---|
| YouTube Music | Audio, search, similar songs, artists, covers | not needed |
| [Deezer](https://developers.deezer.com/api) | Album, year, genre | not needed |
| [LRCLIB](https://lrclib.net/docs) | Lyrics | not needed |
| Spotify, Apple Music, Deezer | Song names from a playlist you gave a link to | not needed |
| [loved.music](https://loved.music), [Soul Over AI](https://souloverai.com) | Lists of AI artists, CC BY 4.0 | not needed |
| [PyPI](https://pypi.org/project/yt-dlp/) | A newer yt-dlp if audio stops opening | not needed |
| YouTube Data API | Your playlists and liked songs, [optional](GOOGLE.md) | your own key and sign-in |

## YouTube Music

- Search and mixes: [ytmusicapi](https://github.com/sigma67/ytmusicapi). Audio: [yt-dlp](https://github.com/yt-dlp/yt-dlp). Both libraries are unofficial.
- **This goes against the [YouTube Terms](https://www.youtube.com/t/terms).** A temporary block by IP address and complaints about the repository are possible. The account is not used for audio.
- Songs are not saved to disk.
- About one audio request in ten gets a 403 at random, a retry helps.
- Without JavaScript only one yt-dlp client (`visionos`) gives audio now. If it fails, we try `tv_samsung` (it needs Node or Deno, so only on the PC), then look for a newer yt-dlp on PyPI: at most once in six hours, with a SHA-256 check and only if updates are on.
- The radio of one song always returns the same list, so we go on searching from the songs we found.
- YouTube may refuse audio to GitHub servers, so the emulator test plays a generated tone instead.

## Playlist import

- Spotify and Apple Music pages open without signing in and show the first 100 songs. Their format is not documented and may change.
- We build the request address ourselves from the playlist number, other addresses are not opened.
- Each song is searched in YouTube Music and compared by title, artist and length. Songs that were not found are listed.

## Deezer and LRCLIB

- Of 6 songs checked, Russian and foreign, both databases found all. MusicBrainz answered for 2, iTunes for 5.
- Answers are kept on the device so as not to ask twice.
- The year is taken from the song, not the album: reissues have a late album date.
- Lyrics belong to their authors. They are shown only inside the app.
