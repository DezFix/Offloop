<div align="center">

<img src="packaging/logo.png" width="120" alt="Offloop logo">

# Offloop

**A music player that finds new songs for you**

[![Release](https://img.shields.io/github/v/release/DezFix/Offloop?label=release&color=blue)](https://github.com/DezFix/Offloop/releases/latest)
[![License](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Android-blue)

**English** · [Русский](README.ru.md)

[Download](https://github.com/DezFix/Offloop/releases/latest) · [What's new](https://github.com/DezFix/Offloop/releases) · [Report a bug](https://github.com/DezFix/Offloop/issues)

</div>

Streaming services tend to play the same songs in circles. Offloop starts with songs similar to what you like, learns from what you finish, like and skip, and sometimes tries something different. It works on Windows and Android, without ads and without an account.

> **Before you install:** Offloop plays audio from YouTube Music through unofficial libraries. This goes against the YouTube Terms of Service. Details are in [Limitations](#limitations).

## Features

- **Surprise me.** One button plays a song you haven't heard. The next one stays hidden until you peek.
- **No repeats.** Played songs don't come back unless you play them yourself or change the setting.
- **Discoveries.** Little-known artists close to your taste and recent songs.
- **Weekly picks.** 30 new songs for your taste, refreshed every Monday.
- **Mixes for the moment.** Study, road, workout, sleep, games, films and holidays. A good mix can be saved as a playlist.
- **Song card.** Album, year, genre, similar artists and synced lyrics.
- **Sound.** 10-band equalizer, the same loudness for every song, crossfade and a sleep timer.
- **Google sync, if you want it.** The same playlists and liked songs on your PC, phone and in YouTube Music.
- **Playlist import.** Paste a link from Spotify, Apple Music, Deezer or YouTube Music, and Offloop finds the same songs.
- **Shared history on PC and phone.** Exchange data with a QR code over your home Wi-Fi or with a file, no cloud.
- **Only what you want.** Block an artist entirely. AI-made music is skipped using the open lists of [loved.music](https://loved.music) and [Soul Over AI](https://souloverai.com) (CC BY 4.0).
- **Widget and Android Auto.** Start the music even when the app is closed. For the car, allow unknown sources in Android Auto developer settings.
- **Updates itself.** On Windows when you close it, on Android with one button.

## Install

| File | Who it is for |
|---|---|
| `Offloop-Setup-….exe` | Windows 10 and 11, no administrator rights needed |
| `Offloop-….apk` | Android 8 or newer, 64-bit |

Download them from [Releases](https://github.com/DezFix/Offloop/releases/latest). The Windows installer is not signed yet, so Windows may show a warning.

## Quick start

1. Open Offloop and press **Surprise me**.
2. Like the songs you enjoy and skip the rest: after a few songs the choice gets closer to your taste.
3. If a song is not for you at all, choose **Never play again**.
4. To have the same playlists on your phone, [connect Google](docs/GOOGLE.md).

## Limitations

- **Unofficial access to YouTube Music.** Audio comes through [ytmusicapi](https://github.com/sigma67/ytmusicapi) and [yt-dlp](https://github.com/yt-dlp/yt-dlp). This goes against the YouTube Terms of Service and may stop working at any time. Use it at your own risk.
- **Early version.** Some things may change or break.
- **Songs are not saved to disk**, so you need the internet.

Offloop is not affiliated with Google, YouTube, Deezer or LRCLIB. If you like an artist, support them.

## Privacy

Settings and history stay on your device. There is no telemetry. YouTube, Deezer and LRCLIB see song requests and your IP address, but not your name. GitHub and PyPI provide updates and the list of AI artists, and the service in your link sees which playlist you import. If you sign in to Google, only your playlists and liked songs are sent there.

## Documentation

| Document | What it covers |
|---|---|
| [Google sync](docs/GOOGLE.md) | How to connect an account and a phone |
| [How songs are chosen](docs/RECOMMENDATIONS.md) | Similarity, taste, experiments |
| [Sources and limits](docs/API-LIMITS.md) | Where audio, lyrics and facts come from |
| [Architecture](docs/ARCHITECTURE.md) | Modules, data, REST API, build |

## Build

You need [Python 3.12](https://www.python.org/downloads/) or newer. On Windows, double-click `start.bat`. On other systems:

```bash
python -m venv .venv
.venv/bin/pip install -e ".[desktop]"
.venv/bin/offloop
```

`offloop --browser` opens the player in a browser. For tests, run `pip install -e ".[dev]"`, then `pytest`.

## Support

Offloop is free. If you find it useful, you can support it on [Ko-fi](https://ko-fi.com/dezfix).

## License

[GPL-3.0](LICENSE).
