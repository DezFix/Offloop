<img src="packaging/logo.png" width="140" alt="">

# Offloop

> A music player that finds new songs for you, so you don't have to look for them.

[Русская версия](README.ru.md)

Streaming services tend to play the same songs in circles. Offloop does the opposite: it starts with songs similar to what you like, learns from what you finish, like and skip, never repeats a song on its own, and sometimes tries something different.

**Status:** early version 0.3, for Windows and Android. Interface in English and Russian.

## Features

- **Surprise me**: one button plays a song you haven't heard. The next song stays hidden until you peek.
- **Discoveries**: little-known artists close to your taste, mixed with songs that came out recently.
- **Games and films**: two modes of their own, one plays only game music, the other songs and themes from films and series.
- **Holiday surprises**: a separate card for New Year, Valentine's Day and Halloween. Holiday songs don't affect your taste.
- **Learns your taste** on your device, with occasional experiments in other genres. You choose how often. A listener card shows what it thinks of you.
- **Mixes for the moment**: study, road, workout, sleep and more. Songs are picked to your taste, and a good mix can be saved as a playlist.
- **Playlists and song cards**: album, similar songs and your play count without starting the song. A playlist suggests what would fit in it.
- **Windows tray**: hide the window, keep the music, with pause and next right by the clock.
- **No repeats**: played songs don't come back unless you play them yourself or change the setting.
- **Song card**: album, year, genre, artist, similar artists and synced lyrics.
- **10-band equalizer** right next to the volume, with presets, low and high cut filters, stereo width, the same loudness for every song, crossfade and a sleep timer.
- **Optional Google sync**: the same playlists and liked songs on your PC, phone and in YouTube Music. Connect the phone by scanning a QR code on your PC. [How to set it up](docs/GOOGLE.md) (in Russian, the steps are also in the app).
- **Updates itself** from GitHub Releases: on Windows when you close it, on Android with one button.
- **No ads, no telemetry, no account needed.** Your data stays on your device.

## Install

Builds are published in [Releases](https://github.com/DezFix/Offloop/releases).

- **Windows 10 and 11:** `Offloop-Setup-….exe`, no administrator rights needed. It isn't signed yet, so Windows may show a warning.
- **Android 8 or newer, 64-bit:** `Offloop-….apk`.

## Run from source

You need [Python 3.12](https://www.python.org/downloads/) or newer. On Windows, double-click `start.bat`. On other systems:

```
python -m venv .venv
.venv/bin/pip install -e ".[desktop]"
.venv/bin/offloop
```

Without its own window: `offloop --browser`. Tests: `pip install -e ".[dev]"`, then `pytest`.

## Please read

Offloop is not affiliated with Google, YouTube, Deezer or LRCLIB. It plays YouTube Music audio through unofficial libraries ([ytmusicapi](https://github.com/sigma67/ytmusicapi), [yt-dlp](https://github.com/yt-dlp/yt-dlp)). This goes against the YouTube Terms of Service and may stop working at any time. Use it at your own risk. Songs are not saved to disk. If you like an artist, support them.

Documentation for developers is in [docs](docs/ARCHITECTURE.md), in Russian.

## Support

Offloop is free and has no ads. If you like it, you can [buy me a coffee on Ko-fi](https://ko-fi.com/dezfix).

## License

[GPL-3.0](LICENSE)
