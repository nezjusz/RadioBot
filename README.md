# RadioBot
A Discord bot which plays streams (m3u, etc.)

RadioBot joins a voice channel and plays an internet radio stream from a
configurable playlist/stream link. It supports slash commands and restricts
settings changes to server administrators.

## Features
- Plays direct stream URLs and `.m3u` / `.m3u8` playlists (nested playlists are resolved automatically).
- Admin-only settings: playlist link, auto-leave-when-empty, and 24/7 mode.
- Volume control (0-100%).
- Manual disconnect.

## Setup
1. Install Python 3.10+.
2. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
3. Make sure `ffmpeg` is installed and available in your PATH (or set `ffmpeg_executable` in `config.json`).
4. Create a bot application at <https://discord.com/developers/applications>, enable the **Server Members Intent** and **Voice States Intent**, and invite it with `bot` + `applications.commands` scopes.
5. Copy `.env.example` to `.env` and put your token in `DISCORD_TOKEN`.

## Running
```
python bot.py
```

## Slash Commands
| Command | Who | Description |
| --- | --- | --- |
| `/join` | Everyone | Join your voice channel and start the radio. |
| `/leave` | Everyone | Disconnect the bot from the voice channel. |
| `/volume <0-100>` | Everyone | Set the playback volume. |
| `/settings` | Everyone | Show the current configuration. |
| `/setplaylist <url>` | Admin | Set the radio playlist/stream link. |
| `/setautoleave <true/false>` | Admin | Leave when the channel is empty. |
| `/set247 <true/false>` | Admin | Stay connected 24/7 and auto-rejoin if disconnected. |

"Admin" means a user with the **Administrator** permission, or a user/role listed
in `admin_user_ids` / `admin_role_ids` in `config.json`.

## Notes
- A playlist link must be configured (via `/setplaylist`) before the bot can play.
- 24/7 mode overrides auto-leave: the bot stays and reconnects if it is kicked or disconnected.
