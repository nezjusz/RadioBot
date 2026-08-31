import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_GLOBAL = {
    "ffmpeg_executable": "ffmpeg",
}

DEFAULT_GUILD = {
    "playlist_url": "",
    "volume": 50,
    "stay": True,
}

GLOBAL_CONFIG = BASE_DIR / "config.json"
CONFIG_DIR = BASE_DIR / "config"


def load_global() -> dict:
    """Load global (bot-wide) config — e.g. ffmpeg path. Not per-guild."""
    if GLOBAL_CONFIG.exists():
        try:
            with GLOBAL_CONFIG.open("r", encoding="utf-8") as f:
                data = json.load(f)
            merged = DEFAULT_GLOBAL.copy()
            merged.update(data)
            return merged
        except (json.JSONDecodeError, OSError):
            pass
    merged = DEFAULT_GLOBAL.copy()
    save_global(merged)
    return merged


def save_global(settings: dict) -> None:
    with GLOBAL_CONFIG.open("w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)


def load_guild(guild_id: int) -> dict:
    """Load per-guild settings, creating the file from defaults on first use."""
    CONFIG_DIR.mkdir(exist_ok=True)
    path = CONFIG_DIR / f"{guild_id}.json"
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            merged = DEFAULT_GUILD.copy()
            merged.update(data)
            return merged
        except (json.JSONDecodeError, OSError):
            pass
    merged = DEFAULT_GUILD.copy()
    save_guild(guild_id, merged)
    return merged


def save_guild(guild_id: int, settings: dict) -> None:
    CONFIG_DIR.mkdir(exist_ok=True)
    path = CONFIG_DIR / f"{guild_id}.json"
    with path.open("w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
