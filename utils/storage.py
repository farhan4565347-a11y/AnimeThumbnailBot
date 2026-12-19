import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

from config import Config

ACCENT_THEMES: Dict[str, Dict[str, str]] = {
    "neon_green": {"name": "Neon Green", "hex": "#42E66C", "dark": "#07140B"},
    "cyber_cyan": {"name": "Cyber Cyan", "hex": "#22D3EE", "dark": "#061318"},
    "crimson_red": {"name": "Crimson Red", "hex": "#F43F5E", "dark": "#18070C"},
    "royal_gold": {"name": "Royal Gold", "hex": "#FACC15", "dark": "#171305"},
    "electric_violet": {"name": "Electric Violet", "hex": "#A855F7", "dark": "#12081A"},
}

DEFAULT_TEMPLATE: Dict[str, Any] = {
    "watermark": "@ToonFlix_Hindi",
    "cta_text": "DOWNLOAD NOW",
    "badge_label": "AUTO",  # AUTO -> ANIME / MOVIE / OVA, or custom text
    "accent_theme": "neon_green",
    "accent_color": "#42E66C",
    "language_override": "AUTO",  # AUTO -> uses TMDB/AniList original language
    "show_info_card": True,
    "use_tmdb_logo": True,
    "target_channel": Config.DEFAULT_CHANNEL,
}


class TemplateStorage:
    """Persistent JSON storage for saved thumbnail templates and channel settings."""

    def __init__(self, path: Optional[Path] = None) -> None:
        Config.ensure_dirs()
        self.path = path or (Config.DATA_DIR / "settings.json")
        self._data: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        if self.path.exists():
            try:
                with self.path.open("r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    return raw
            except Exception:
                pass
        return {"global_template": deepcopy(DEFAULT_TEMPLATE), "users": {}}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)
        tmp.replace(self.path)

    def get_template(self, user_id: Optional[int] = None) -> Dict[str, Any]:
        base = deepcopy(DEFAULT_TEMPLATE)
        base.update(self._data.get("global_template", {}))
        if user_id is not None:
            user_cfg = self._data.get("users", {}).get(str(user_id), {})
            base.update(user_cfg)
        if not base.get("target_channel") and Config.DEFAULT_CHANNEL:
            base["target_channel"] = Config.DEFAULT_CHANNEL
        return base

    def update_user_template(self, user_id: int, **kwargs: Any) -> Dict[str, Any]:
        users = self._data.setdefault("users", {})
        entry = users.setdefault(str(user_id), {})
        for k, v in kwargs.items():
            entry[k] = v
        if "accent_theme" in kwargs and kwargs["accent_theme"] in ACCENT_THEMES:
            entry["accent_color"] = ACCENT_THEMES[kwargs["accent_theme"]]["hex"]
        self._save()
        return self.get_template(user_id)

    def reset_user_template(self, user_id: int) -> Dict[str, Any]:
        users = self._data.setdefault("users", {})
        users.pop(str(user_id), None)
        self._save()
        return self.get_template(user_id)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "total_users": len(self._data.get("users", {})),
            "generated_count": int(self._data.get("generated_count", 0)),
            "published_count": int(self._data.get("published_count", 0)),
        }

    def increment_stat(self, key: str) -> None:
        self._data[key] = int(self._data.get(key, 0)) + 1
        self._save()
