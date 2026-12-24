# Google sync

**English** · [Русский](GOOGLE.ru.md)

Liked songs and playlists become the same in Offloop on your PC, on your phone and in YouTube Music. Signing in is optional: music plays without it, and the account is not used for audio.

## Connecting

Everyone uses their own key. A shared key cannot be hidden in open source code, and all users would share its daily limit.

1. Create a project in [Google Cloud](https://console.cloud.google.com/projectcreate). No bank card is needed.
2. Turn on [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) in it.
3. In [Google Auth Platform](https://console.cloud.google.com/auth/overview) enter a name and email, type External. Then press **Publish app** in Audience: in Testing mode the sign-in is lost after 7 days.
4. In [Clients](https://console.cloud.google.com/auth/clients) create a key of the type **TVs and Limited Input devices**.
5. In Offloop open **Settings → Google**, enter the Client ID and Client secret, then enter the code you see at google.com/device.
6. Phone: press **Connect a phone** on the PC, then **Scan QR code** in **Settings → Google** on the phone. Without a camera you can enter the same key and sign in again.

Google will warn you that the app is not verified. This is expected: verification is for public apps, and this is your personal key.

The error `403 access_denied` at sign-in means that the project is still in Testing mode: press **Publish app** in Audience.

## QR code

The code contains the Client ID, Client secret and sign-in (refresh token), so the devices do not need a common network. Anyone who reads the code gets access to YouTube: it appears only when you press the button and hides after two minutes. The devices share one sign-in: disconnecting Google on the PC also disconnects the phone, disconnecting on the phone does not affect the PC.

## How syncing works

- It runs 15 seconds after a change and every 15 minutes while Offloop is open.
- The first time, the lists are added together and nothing is deleted. Playlists with the same name are merged.
- After that, added and removed songs are carried over in both directions.
- If more than 20 songs disappear at once and this is more than half of the list, Offloop asks first.
- If you delete a playlist on one side, it stays on the other, and syncing is turned off for it.
- New playlists are created as private in YouTube.
- Only videos from the Music category are taken from liked videos. Playlists where less than half is music are off, you can turn them on by hand.
- Only music stays in Offloop playlists: the Music category or a " - Topic" channel. Ordinary videos are removed only from Offloop and stay in YouTube. Songs added in Offloop itself are not removed.
- The order of songs is not synced.

## Limitations

- Google gives 10,000 units a day, and one change costs 50. This is about 200 changes a day, the rest is carried over tomorrow.
- The key and sign-in are kept in `offloop.db` without encryption, like the other data. They do not get into the settings file. **Disconnect Google** revokes the sign-in and erases it.
- The access is called "manage your YouTube account": Google has no narrower one that allows changing playlists and likes.

Code: `offloop/google.py`, tests: `tests/test_google.py`.
