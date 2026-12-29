# Architecture

**English** · [Русский](ARCHITECTURE.ru.md)

## Overview

```mermaid
flowchart LR
  subgraph D["One device: PC or phone"]
    W[App window] --> F[Flask on 127.0.0.1]
    F --> C[Algorithm]
    F --> DB[(SQLite)]
  end
  F -->|search, similar, audio| Y[YouTube Music]
  F -->|album, year, lyrics| I[Deezer, LRCLIB]
  F <-->|exchange by QR code, on request| D2[Offloop on another device]
  F <-->|playlists and liked songs, optional| G[YouTube Data API]
  W -->|covers| Y
```

Offloop on the PC and on the phone are two separate apps. Each has its own database. Data can be shared with a QR code exchange or a file, and playlists and liked songs also through a Google account.

The code is shared. Inside each app Flask works only for its own window and listens on `127.0.0.1`. Audio goes through the local server: it gets the address from YouTube and passes the song in parts to an `<audio>` element. Two such elements give a crossfade, Web Audio handles the equalizer and equal loudness.

## Audio

Web Audio chain: own gain of each song → headroom → low cut → 10 bands → high cut → stereo width → smoothing → limiter → speakers. The loudness of a song (LUFS) is measured by YouTube itself, the server takes it from the `player` answer and remembers it for 30 days. The player brings all songs to -14 LUFS and boosts by no more than 9 dB. Headroom is counted from the highest point of the curve so that raised bands do not distort.

If a song does not open, the player retries from the same place and then takes the next one. Buttons on the lock screen and headset work through the Media Session API, on Android through `MusicService`.

## Stack

| Part | Choice | Why |
|---|---|---|
| Server | Python 3.12+, Flask, Waitress | The author's choice, works on Windows |
| Database | SQLite from the standard library | One file, fewer dependencies for the phone |
| Network | requests | Its own certificates, works on Android too |
| Interface | HTML, CSS, JavaScript without a build | Easier to contribute |
| PC window | pywebview | Lighter than Electron, stays in Python |
| Tests | pytest, no network | Fast and the same for everyone |

All required dependencies are written in pure Python. This is a condition for the phone build, new ones are added only after this check.

## Phone

A separate Android app: Chaquopy runs the same Python inside the APK, and WebView shows the screen. No computer is needed. There is little Android code of our own:

- `Player`: starts Python and holds the page. There is one page and it lives apart from the window, so music can start without it;
- `MainActivity`: window, files, camera, updates;
- `MusicService`: keeps music in the background, shows it in the notification shade and on the lock screen, listens to headset buttons, gives the list to Android Auto;
- `Widget`: widget with the song and buttons.

The page sends the list for the car (`tellMenu`), the phone keeps it and shows it even when Offloop is closed. The service is open to other apps, otherwise the car would not see it, so from outside it accepts only three buttons and items from this list.

The page talks to the phone through `OffloopPhone` (`tellPhone` in `app.js`). There is no such object on the PC, and the page works as usual.

If WebView goes silent in the background on some phones, we will play through ExoPlayer, the screen and algorithm will not change.

iPhone is not planned for now: building needs a Mac, installing needs an Apple developer account.

## Google

Sign-in by code (OAuth for limited-input devices): it is the same on the PC and phone and needs no return address. Syncing is three-way: the `google_base` table remembers what was the same last time, so it is clear where a song was added and where it was removed. More: [Google sync](GOOGLE.md).

## Copy and exchange

`backup.py` makes a copy (without Google keys) and merges it with the database. Plays are matched by song and time, the latest mark wins, playlists are matched by `uid`, Google link or name. The `gone` table remembers removals. A file only adds, an exchange also counts removals. Clearing the history affects only its own device.

`swap.py`: on request the PC opens a separate port on the home network for five minutes and one exchange. The key is only in the QR code and is never sent over the network, both copies are signed with it (HMAC-SHA256). The copies themselves are not encrypted, so do not exchange on someone else's network.

## Translation

Labels in `app.js` are wrapped in `L("…")`, the translation is in `lang.js`. The server answers in Russian, and the page translates the answer with the same dictionary. `tests/test_lang.py` checks that nothing is missing. To add a language, you need one more dictionary and an item in the **Language** setting.

## Modules

```text
offloop/
  __main__.py       start on the PC: server and window
  server.py         local server, shared by PC and phone
  app.py            REST API
  core.py           choice of songs (no network or database)
  finds.py          Discoveries: little-known and new (no network or database)
  youtube.py        search, similar songs and audio from YouTube Music
  info.py           album and year from Deezer, lyrics from LRCLIB
  links.py          playlists of other services by link
  ailist.py         lists of AI artists
  engine.py         newer yt-dlp if audio stops opening
  backup.py         data copy and merge
  swap.py           exchange between PC and phone
  google.py         sync of playlists and liked songs
  update.py         updates from GitHub Releases
  window.py         Windows window: own title bar and zoom
  tray.py           tray icon and a block on a second start
  db.py             SQLite storage
  settings.py       default values and check of settings
  web/              interface
android/            Android app
packaging/          Windows installer
tests/              algorithm, API and checks of the built apps
start.bat           start with a double click
```

## Build

GitHub Actions (`.github/workflows/build.yml`) builds everything after each change in the code:

| Part | What it does |
|---|---|
| Windows | Tests, PyInstaller, Inno Setup, then installs and starts the finished program |
| Android | APK with Gradle and Chaquopy, then an emulator check: audio, screen off, headset, start without a window |
| Release draft | Only for `v…` tags: puts both files in a release draft |

The APK is signed with a debug key for now. It is kept in the build cache: if the cache is lost, the new version will have to be installed from scratch, with loss of data. A permanent signature is needed before a public release.

## Data

| Table | Contents |
|---|---|
| `track` | Song, genre, cover, link, "does not play" mark |
| `near` | Similar songs and their place in the list (cache) |
| `info` | Facts, lyrics and artists (cache) |
| `play` | What played, why it was chosen, how much was heard, the reaction |
| `mark` | Liked and "Never play again" |
| `playlist`, `playlist_item` | Playlists |
| `artist_ban` | Blocked artists |
| `gone` | What was removed and when, for the exchange |
| `setting` | Settings: key and value |
| `google`, `google_list`, `google_base` | Sign-in, chosen playlists, state of the last sync |

The `offloop.db` file is in `%LOCALAPPDATA%\Offloop`. The `OFFLOOP_DATA` variable sets another place.

## REST API

| Method | Purpose |
|---|---|
| `GET /api/state` | Settings, liked songs, history, playlists |
| `POST /api/next` | Next song and a spare one. `surprise: true`: an experiment |
| `GET /api/fresh` | New songs for the home page |
| `GET /api/week` | Weekly picks: 30 songs, the same from Monday to Sunday, and which were heard |
| `GET /api/taste` | What the app has learned |
| `GET /api/tracks/<id>/facts`, `/lyrics` | Facts and lyrics |
| `GET /api/artists/<id>` | Artist page |
| `GET /api/google`, `POST /api/google/<action>` | Sign-in and sync |
| `GET /api/search` | Search by text (`q`), genre (`style`) or playlist (`list`) |
| `GET /api/styles` | Genres of the listener's country |
| `GET /api/library` | Order of mixes and frequent artists |
| `POST /api/mix/<theme>` | Mix on a theme. One a day, `again: true`: make another |
| `GET /api/stream/<id>` | Audio of a song in parts |
| `POST /api/tracks/<id>/check` | The song did not play: is it the song or the connection |
| `POST /api/plays`, `POST /api/plays/<id>/end` | Song started, song ended |
| `PUT`, `DELETE /api/marks/<like or ban>/<id>` | Liked, "Never play again" |
| `PUT`, `DELETE /api/artists/<id>/ban` | Block an artist |
| `GET`, `POST /api/import` | Playlist import by link and its progress |
| `GET`, `POST /api/backup` | Data copy |
| `GET /api/swap`, `POST /api/swap/<open, join, close>` | Exchange with another device |
| `POST`, `PATCH`, `DELETE /api/playlists…` | Playlists and songs in them |
| `GET /api/playlists/<id>/about`, `/similar` | Albums of the songs and what fits the playlist |
| `GET /api/tracks/<id>/card`, `/similar` | Number of plays, similar songs |
| `PUT /api/tray` | Song and menu for the tray icon |
| `PATCH /api/settings`, `POST /api/settings/reset` | Change or restore settings |
| `POST /api/history/clear` | Forget the history |

The server answers only Offloop itself: it checks the address, the origin of the request and the `X-Offloop` header. So a site open in a browser cannot control the player. The exchange uses a separate port (`swap.py`) with nothing else on it.
