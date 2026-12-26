"""Where files live, and loading and saving the settings."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from .prefs import Settings, from_json, to_json

APP = "repo-manager"


def stamp(now: datetime) -> str:
    """Return a time as used at the front of saved file names."""
    return f"{now:%Y-%m-%dT%H%M%S}"


def _base(env: Mapping[str, str], variable: str, fallback: str) -> Path:
    """Return an XDG folder; relative values are ignored, as the XDG rules say."""
    value = env.get(variable, "")
    return Path(value) if value.startswith("/") else Path.home() / fallback


def settings_file(env: Mapping[str, str]) -> Path:
    """Return where the settings are kept."""
    return _base(env, "XDG_CONFIG_HOME", ".config") / APP / "settings.json"


def log_folder(env: Mapping[str, str]) -> Path:
    """Return where the logs are kept."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Logs/Repo Manager"
    return _base(env, "XDG_STATE_HOME", ".local/state") / APP


def load_settings(path: Path, now: datetime) -> Settings:
    """Return the saved settings, or fresh ones when there are none that can be read.

    Args:
        path: The settings file.
        now: Used to name a damaged file, which is set aside rather than overwritten.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return Settings()
    except UnicodeDecodeError:
        text = ""
    settings = from_json(text)
    if settings is None:
        path.rename(path.with_name(f"{stamp(now)}-{path.name}.bak"))
        return Settings()
    return settings


def save_settings(path: Path, settings: Settings) -> str:
    """Write the settings in one atomic step; return the problem, or an empty string.

    Args:
        path: The settings file; its folder is made when missing.
        settings: What to save.
    """
    partial = path.with_name(path.name + ".new")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(to_json(settings), encoding="utf-8", errors="surrogateescape")
        os.replace(partial, path)
    except OSError as error:
        return str(error)
    return ""
