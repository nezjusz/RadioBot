# RadioBot
A Discord bot which plays streams (m3u, etc.)

RadioBot joins a voice channel and plays an internet radio stream from a
configurable playlist/stream link. It supports slash commands and restricts
settings changes to server administrators.

## Features
- Plays direct stream URLs and `.m3u` / `.m3u8` playlists (nested playlists are resolved automatically).
- Per-server settings: playlist link and volume.
- Volume control (0-100%).
- Manual disconnect.

## Supported links
The bot only accepts **HTTP(S) URLs** (set via `/setplaylist`) — no local file paths:
- **Direct audio streams** — Icecast/Shoutcast endpoints, `.mp3`, `.aac`, etc. Passed straight to FFmpeg.
- **`.m3u` / `.m3u8` playlists** — resolved to the first concrete stream URL. Nested
  playlists are followed recursively up to 3 levels deep.

Anything FFmpeg can decode is playable; the URL body is handed to FFmpeg when it is not
an m3u playlist.

## Setup
1. Install Python 3.10+.
2. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
3. FFmpeg is required. By default the bot uses `ffmpeg` from your PATH. If it is not
   installed, `imageio-ffmpeg` (installed via `requirements.txt`) is used automatically
   and downloads a static FFmpeg binary. You can also set the global `config.json` ->
   `ffmpeg_executable` to a specific `ffmpeg` path.
4. Create a bot application at <https://discord.com/developers/applications>, enable the **Server Members Intent** and **Voice States Intent**, and invite it with `bot` + `applications.commands` scopes.
5. Copy `.env.example` to `.env` and put your token in `DISCORD_TOKEN`.

## Running
```
python main.py
```

## Slash Commands
| Command | Who | Description |
| --- | --- | --- |
| `/join` | Everyone | Join your voice channel and start the radio. |
| `/leave` | Everyone | Disconnect the bot from the voice channel. |
| `/volume <0-100>` | Everyone | Set the playback volume. |
| `/settings` | Everyone | Show the current configuration. |
| `/setplaylist <url>` | Admin | Set the radio playlist/stream link. |
| `/stay [true\|false]` | Admin | Toggle whether the bot stays in VC or leaves when empty (`/stay` toggles, `/stay true`/`/stay false` set it). |

"Admin" means a user with the **Administrator** permission in the server.

## Notes
- A playlist link must be configured (via `/setplaylist`) before the bot can play.
- Whether the bot stays or leaves when the channel empties is controlled per server by
  `/stay` (default: stay). When staying, it self-mutes and stops the stream (saving
  bandwidth) while empty, then unmutes and resumes when someone joins. The bot is always
  self-deafened.
- Settings are stored per server in `config/<guild_id>.json`; global settings (like the
  FFmpeg path) live in `config.json`.

