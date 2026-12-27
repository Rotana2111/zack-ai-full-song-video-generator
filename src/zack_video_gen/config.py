"""Application configuration, directory management, and secure credential handling.

API keys are NEVER hardcoded. Keys are resolved in priority order:
1. Runtime override provided in memory
2. Environment variables / .env file
3. OS secure credential store (Windows Credential Manager via `keyring`)
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict, Optional

from dotenv import load_dotenv

try:
    import keyring
except Exception:  # pragma: no cover - optional fallback if keyring backend unavailable
    keyring = None  # type: ignore

KEYRING_SERVICE = "ZackAIFullSongVideoGenerator"

KNOWN_SECRET_KEYS = (
    "GEMINI_API_KEY",
    "RUNWAY_API_KEY",
    "CUSTOM_VIDEO_API_URL",
    "CUSTOM_VIDEO_API_KEY",
)


def get_app_root() -> Path:
    """Return the runtime root directory (supports PyInstaller frozen builds)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_user_data_dir() -> Path:
    """Return writable persistent user data directory for projects, cache, and SQLite DB."""
    override = os.environ.get("ZACK_VIDEO_GEN_DATA_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            base = Path(local_app_data) / "ZackAIFullSongVideoGenerator"
        else:
            base = Path.home() / ".zack_ai_video_generator"
    else:
        base = Path.home() / ".zack_ai_video_generator"

    base.mkdir(parents=True, exist_ok=True)
    return base


class AppConfig:
    """Manages filesystem paths, persistent preferences, and secure API keys."""

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.app_root: Path = get_app_root()
        self.data_dir: Path = Path(data_dir) if data_dir else get_user_data_dir()
        self.projects_dir: Path = self.data_dir / "projects"
        self.cache_dir: Path = self.data_dir / "cache"
        self.logs_dir: Path = self.data_dir / "logs"
        self.db_path: Path = self.data_dir / "studio.db"
        self.settings_path: Path = self.data_dir / "settings.json"

        for directory in (self.data_dir, self.projects_dir, self.cache_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)

        # Load .env from workspace / app root if present without overriding real env vars
        env_file = self.app_root / ".env"
        if env_file.exists():
            load_dotenv(env_file, override=False)

        self._runtime_secrets: Dict[str, str] = {}
        self.preferences: Dict[str, object] = self._load_preferences()

    def _load_preferences(self) -> Dict[str, object]:
        if self.settings_path.exists():
            try:
                return json.loads(self.settings_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def save_preferences(self) -> None:
        self.settings_path.write_text(
            json.dumps(self.preferences, indent=2),
            encoding="utf-8",
        )

    def get_pref(self, key: str, default: object = None) -> object:
        return self.preferences.get(key, default)

    def set_pref(self, key: str, value: object) -> None:
        self.preferences[key] = value
        self.save_preferences()

    def get_secret(self, key_name: str) -> str:
        """Retrieve a secret key from runtime memory, environment, or OS keyring."""
        if key_name in self._runtime_secrets and self._runtime_secrets[key_name]:
            return self._runtime_secrets[key_name]

        env_val = os.environ.get(key_name, "").strip()
        if env_val:
            return env_val

        if keyring is not None:
            try:
                val = keyring.get_password(KEYRING_SERVICE, key_name)
                if val:
                    return val.strip()
            except Exception:
                pass
        return ""

    def set_secret(self, key_name: str, value: str, persist: bool = True) -> None:
        """Store a secret key safely in memory and optionally in Windows Credential Manager."""
        cleaned = value.strip()
        self._runtime_secrets[key_name] = cleaned
        if persist and keyring is not None:
            try:
                if cleaned:
                    keyring.set_password(KEYRING_SERVICE, key_name, cleaned)
                else:
                    try:
                        keyring.delete_password(KEYRING_SERVICE, key_name)
                    except Exception:
                        pass
            except Exception:
                pass

    def has_secret(self, key_name: str) -> bool:
        return bool(self.get_secret(key_name))

    def project_dir(self, project_id: str) -> Path:
        path = self.projects_dir / project_id
        for sub in ("clips", "frames", "references", "exports", "temp"):
            (path / sub).mkdir(parents=True, exist_ok=True)
        return path
