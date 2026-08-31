import json
import os
from pathlib import Path

DEFAULT_SETTINGS = {
    "playlist_url": "",
    "auto_leave_when_empty": True,
    "stay_24_7": False,
    "volume": 50,
    "ffmpeg_executable": "ffmpeg",
    "admin_role_ids": [],
    "admin_user_ids": [],
}

SETTINGS_FILE = Path(__file__).parent / "config.json"


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            with SETTINGS_FILE.open("r", encoding="utf-8") as f:
                data = json.load(f)
            merged = DEFAULT_SETTINGS.copy()
            merged.update(data)
            return merged
        except (json.JSONDecodeError, OSError):
            pass
    return DEFAULT_SETTINGS.copy()


def save_settings(settings: dict) -> None:
    with SETTINGS_FILE.open("w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
